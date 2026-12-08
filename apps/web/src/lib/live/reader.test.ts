import type { LiveState } from "@lecture-assistant/api-client";
import { afterEach, describe, expect, it, vi } from "vitest";

import { liveSegment, liveSession } from "@/test/live-fixtures";
import { createAuthedClient } from "@/lib/api";
import { createMemoryStore } from "@/lib/auth/token-store";
import { initialTranscript, transcriptReducer, type LiveEvent } from "./events";
import { LiveReader, liveBackoff, liveTransport, type LiveTransport } from "./reader";

const readers: LiveReader[] = [];
afterEach(() => readers.splice(0).forEach((reader) => reader.stop()));
const response = (status = 200) =>
  new Response(null, { status, headers: { "content-type": "text/event-stream" } });
function channel() {
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  const cancelled = vi.fn();
  const stream = new ReadableStream<Uint8Array>({
    start(value) {
      controller = value;
    },
    cancel: cancelled,
  });
  return {
    stream,
    cancelled,
    close: () => controller.close(),
    write: (event: string, data: unknown, id?: string) =>
      controller.enqueue(
        new TextEncoder().encode(
          `${id !== undefined ? `id: ${id}\n` : ""}event: ${event}\ndata: ${JSON.stringify(data)}\n\n`,
        ),
      ),
    raw: (data: string) => controller.enqueue(new TextEncoder().encode(data)),
  };
}
function run(transport: LiveTransport, idleMs?: number) {
  let state = initialTranscript;
  const onEvent = vi.fn((event: LiveEvent) => {
    state = transcriptReducer(state, event);
  });
  const onConnection = vi.fn();
  const reader = new LiveReader({ transport, onEvent, onConnection, backoff: () => 1, idleMs });
  readers.push(reader);
  reader.start();
  return { reader, onEvent, onConnection, state: () => state };
}

describe("live reader", () => {
  it("uses the generated authenticated streaming client with cursor and abort headers", async () => {
    const requests: Request[] = [];
    const store = createMemoryStore({
      accessToken: "bearer-token",
      refreshToken: "r",
      expiresAt: Date.now() + 3_600_000,
    });
    const client = createAuthedClient(store, {
      baseUrl: "http://api.test",
      fetch: async (input) => {
        const request = input as Request;
        requests.push(request);
        if (new URL(request.url).pathname.endsWith("/live"))
          return new Response(
            new ReadableStream({
              start(controller) {
                controller.close();
              },
            }),
            { headers: { "content-type": "text/event-stream" } },
          );
        return Response.json({ session: null, segments: [] });
      },
    });
    const transport = liveTransport(client, "lecture-id");
    const abort = new AbortController();
    expect((await transport.open("42-1", abort.signal)).stream).toBeInstanceOf(ReadableStream);
    expect(requests[0]?.headers.get("Authorization")).toBe("Bearer bearer-token");
    expect(requests[0]?.headers.get("Last-Event-ID")).toBe("42-1");
    abort.abort();
    expect(requests[0]?.signal.aborted).toBe(true);
    await transport.snapshot(17, new AbortController().signal);
    expect(requests[1]?.url).toBe(
      "http://api.test/api/v1/lectures/lecture-id/live/state?after_seq=17",
    );
  });
  it("resumes with Last-Event-ID and catches up finals without duplicates", async () => {
    const first = channel(),
      second = channel();
    const transport: LiveTransport = {
      open: vi
        .fn()
        .mockResolvedValueOnce({ stream: first.stream, response: response() })
        .mockResolvedValue({ stream: second.stream, response: response() }),
      snapshot: vi.fn(async () => ({ session: liveSession(), segments: [liveSegment(2)] })),
    };
    const app = run(transport);
    first.write("snapshot", { session: liveSession(), segments: [liveSegment(0)] }, "100-0");
    first.write("segment.final", liveSegment(1), "100-1");
    first.raw('id: 100-2\nevent: segment.final\ndata: {"seq":2');
    await vi.waitFor(() => expect(app.state().snapshot.segments).toHaveLength(2));
    first.close();
    await vi.waitFor(() => expect(transport.open).toHaveBeenCalledTimes(2));
    expect(vi.mocked(transport.open).mock.calls[1]?.[0]).toBe("100-1");
    expect(vi.mocked(transport.snapshot).mock.calls[0]?.[0]).toBe(1);
    second.write("segment.final", liveSegment(2), "100-2");
    second.write("segment.final", liveSegment(3), "100-3");
    await vi.waitFor(() =>
      expect(app.state().snapshot.segments.map((line) => line.seq)).toEqual([0, 1, 2, 3]),
    );
    app.reader.stop();
    await vi.waitFor(() => expect(second.cancelled).toHaveBeenCalledOnce());
  });

  it("fills a gap larger than 500 before advancing past a trimmed snapshot", async () => {
    const stream = channel();
    const snapshot = vi.fn(async (after: number): Promise<LiveState> => ({
      session: liveSession(),
      segments:
        after < 1000
          ? Array.from({ length: 500 }, (_, index) => liveSegment(after + index + 1))
          : [],
    }));
    const app = run({
      open: async () => ({ stream: stream.stream, response: response() }),
      snapshot,
    });
    stream.write("snapshot", { session: liveSession(), segments: [liveSegment(0)] }, "1-0");
    await vi.waitFor(() => expect(app.state().snapshot.segments).toHaveLength(1));
    stream.write(
      "snapshot",
      {
        session: liveSession(),
        segments: Array.from({ length: 200 }, (_, index) => liveSegment(801 + index)),
      },
      "2000-0",
    );
    await vi.waitFor(() => expect(app.state().snapshot.segments).toHaveLength(1001));
    expect(snapshot.mock.calls.map(([after]) => after)).toEqual([0, 500, 1000]);
    expect(app.state().snapshot.segments.map((line) => line.seq)).toEqual(
      Array.from({ length: 1001 }, (_, index) => index),
    );
  });

  it("keeps a fresh viewer at the latest tail and repairs a failed publication hole", async () => {
    const stream = channel();
    const snapshot = vi.fn<LiveTransport["snapshot"]>(async () => ({
      session: liveSession(),
      segments: [liveSegment(1001), liveSegment(1002)],
    }));
    const app = run({
      open: async () => ({ stream: stream.stream, response: response() }),
      snapshot,
    });
    stream.write(
      "snapshot",
      { session: liveSession(), segments: [liveSegment(999), liveSegment(1000)] },
      "1-0",
    );
    await vi.waitFor(() => expect(app.state().snapshot.segments).toHaveLength(2));
    expect(snapshot).not.toHaveBeenCalled();
    stream.write("segment.final", liveSegment(1002), "3-0");
    await vi.waitFor(() =>
      expect(app.state().snapshot.segments.map((line) => line.seq)).toEqual([
        999, 1000, 1001, 1002,
      ]),
    );
    expect(snapshot.mock.calls[0]?.[0]).toBe(1000);
  });

  it.each([401, 403, 404])(
    "stops permanently on HTTP %s without polling private state",
    async (status) => {
      const transport: LiveTransport = {
        open: vi.fn(async () => ({ response: response(status) })),
        snapshot: vi.fn(async () => ({ session: null, segments: [] })),
      };
      const app = run(transport);
      await vi.waitFor(() => expect(app.onConnection).toHaveBeenLastCalledWith("failed"));
      expect(transport.open).toHaveBeenCalledOnce();
      expect(transport.snapshot).not.toHaveBeenCalled();
    },
  );

  it("uses Postgres fallback after a transient failure and clears an empty Redis cursor", async () => {
    const second = channel(),
      third = channel();
    const open = vi
      .fn<LiveTransport["open"]>()
      .mockRejectedValueOnce(new TypeError("offline"))
      .mockResolvedValueOnce({ stream: second.stream, response: response() })
      .mockResolvedValue({ stream: third.stream, response: response() });
    const app = run({
      open,
      snapshot: async () => ({ session: liveSession(), segments: [liveSegment(0)] }),
    });
    await vi.waitFor(() => expect(open).toHaveBeenCalledTimes(2));
    expect(app.state().snapshot.segments.map((line) => line.seq)).toEqual([0]);
    second.write("snapshot", { session: liveSession(), segments: [liveSegment(0)] }, "7-0");
    second.write("snapshot", { session: liveSession(), segments: [liveSegment(0)] }, "");
    await vi.waitFor(() => expect(app.onEvent.mock.calls).toHaveLength(4));
    second.close();
    await vi.waitFor(() => expect(open).toHaveBeenCalledTimes(3));
    expect(open.mock.calls[2]?.[0]).toBe("");
  });

  it("aborts a stalled stream and retries with bounded exponential delay", async () => {
    const first = channel(),
      next = channel();
    const open = vi
      .fn<LiveTransport["open"]>()
      .mockResolvedValueOnce({ stream: first.stream, response: response() })
      .mockResolvedValue({ stream: next.stream, response: response() });
    const app = run({ open, snapshot: async () => ({ session: null, segments: [] }) }, 20);
    await vi.waitFor(() => expect(open.mock.calls.length).toBeGreaterThanOrEqual(2));
    expect(first.cancelled).toHaveBeenCalledOnce();
    expect(open.mock.calls[0]?.[1].aborted).toBe(true);
    app.reader.stop();
    expect([1, 2, 3, 10, 100].map(liveBackoff)).toEqual([500, 1000, 2000, 10000, 10000]);
  });
});
