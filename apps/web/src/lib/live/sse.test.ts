import { describe, expect, it, vi } from "vitest";
import { readSse, SseDecoder } from "./sse";

describe("SSE decoder", () => {
  it("handles comments, BOM, split CRLF, multiple data lines and inherited/reset IDs", () => {
    const parser = new SseDecoder();
    expect(parser.push("\uFEFF:keepalive\r")).toEqual([]);
    expect(parser.push("\nid: 100-1\r\nevent: segment.final\r\ndata: {\r\ndata: }\r")).toEqual([]);
    expect(parser.push("\n\r\ndata: next\n\nid:\n\ndata: reset\n\n")).toEqual([
      { event: "segment.final", data: "{\n}", id: "100-1" },
      { event: "message", data: "next", id: "100-1" },
      { event: "message", data: "reset", id: "" },
    ]);
  });
  it("ignores NUL IDs, unknown fields and incomplete events", () => {
    const parser = new SseDecoder();
    expect(
      parser.push("id: 1-0\n\nid: bad\0id\nretry: 100\nfuture: yes\ndata: ok\n\ndata: incomplete"),
    ).toEqual([{ event: "message", data: "ok", id: "1-0" }]);
  });
  it("reads fragmented UTF-8 bytes and cancels a pending stream on abort", async () => {
    const bytes = new TextEncoder().encode("id: 8-0\ndata: Français 中文\n\n");
    let controller!: ReadableStreamDefaultController<Uint8Array>;
    const cancelled = vi.fn();
    const stream = new ReadableStream<Uint8Array>({
      start: (value) => {
        controller = value;
      },
      cancel: cancelled,
    });
    const abort = new AbortController();
    const events = vi.fn();
    const read = readSse(stream, abort.signal, events);
    for (const byte of bytes) controller.enqueue(new Uint8Array([byte]));
    await vi.waitFor(() =>
      expect(events).toHaveBeenCalledWith({ event: "message", data: "Français 中文", id: "8-0" }),
    );
    abort.abort();
    await read;
    expect(cancelled).toHaveBeenCalledOnce();
  });
  it("commits event cursors only after callbacks complete and leaves an incomplete later ID uncommitted", async () => {
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(
          new TextEncoder().encode("id: 1-0\ndata: first\n\nid: 2-0\ndata: incomplete"),
        );
        controller.close();
      },
    });
    const ids: string[] = [];
    await readSse(
      stream,
      new AbortController().signal,
      () => undefined,
      (id) => ids.push(id),
    );
    expect(ids).toEqual(["1-0"]);
    const failed = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new TextEncoder().encode("id: 3-0\ndata: failed\n\n"));
        controller.close();
      },
    });
    await expect(
      readSse(
        failed,
        new AbortController().signal,
        () => {
          throw new Error("retry");
        },
        (id) => ids.push(id),
      ),
    ).rejects.toThrow("retry");
    expect(ids).toEqual(["1-0"]);
  });
});
