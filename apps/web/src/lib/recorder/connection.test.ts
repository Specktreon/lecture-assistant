import { afterEach, describe, expect, it, vi } from "vitest";

import {
  CLOSE_ENDED,
  CLOSE_PROTOCOL,
  CLOSE_REPLACED,
  RecorderConnection,
  defaultBackoff,
  encodeFrame,
  type ConnectionOptions,
  type ServerMessage,
  type SocketLike,
} from "./connection";
import { MemoryFrameStore } from "./frame-store";
import { FRAME_BYTES } from "./pcm";

class FakeSocket implements SocketLike {
  binaryType = "";
  readyState = 0;
  sent: Array<string | ArrayBuffer> = [];
  onopen: SocketLike["onopen"] = null;
  onmessage: SocketLike["onmessage"] = null;
  onclose: SocketLike["onclose"] = null;
  onerror: SocketLike["onerror"] = null;

  send(data: string | ArrayBuffer) {
    if (this.readyState !== 1) throw new Error("Socket is closed");
    this.sent.push(data);
  }

  open(nextSeq = 0) {
    this.readyState = 1;
    this.onopen?.({});
    this.message({ type: "hello_ack", next_seq: nextSeq, status: "live" });
  }

  message(message: ServerMessage) {
    this.onmessage?.({ data: JSON.stringify(message) });
  }

  close(code = 1000) {
    this.readyState = 3;
    this.onclose?.({ code });
  }

  frames() {
    return this.sent
      .filter((data): data is ArrayBuffer => typeof data !== "string")
      .map((frame) => new DataView(frame).getUint32(0, false));
  }

  controls() {
    return this.sent
      .filter((data): data is string => typeof data === "string")
      .map((data) => JSON.parse(data) as { type: string; last_seq?: number });
  }
}

function deferred() {
  let resolve!: () => void;
  const promise = new Promise<void>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

async function settle() {
  for (let i = 0; i < 80; i++) await Promise.resolve();
}

const active: RecorderConnection[] = [];
afterEach(() => {
  for (const connection of active.splice(0)) connection.dispose();
  vi.useRealTimers();
});

function setup(store = new MemoryFrameStore(), overrides: Partial<ConnectionOptions> = {}) {
  const sockets: FakeSocket[] = [];
  const ticket = vi.fn(async () => ({ ticket: "single use", ingestUrl: "ws://ingest.test/" }));
  const onState = vi.fn();
  const onMessage = vi.fn();
  const socket = vi.fn(() => {
    const result = new FakeSocket();
    sockets.push(result);
    return result;
  });
  const connection = new RecorderConnection({
    sessionId: "recording",
    store,
    ticket,
    socket,
    onState,
    onMessage,
    ...overrides,
  });
  active.push(connection);
  return { connection, store, ticket, sockets, socket, onState, onMessage };
}

describe("recorder connection", () => {
  it("encodes sequence numbers in network order before unchanged PCM bytes", () => {
    const frame = Uint8Array.of(0x12, 0x34);
    expect([...new Uint8Array(encodeFrame(0x01020304, frame))]).toEqual([1, 2, 3, 4, 0x12, 0x34]);
    expect(defaultBackoff(1)).toBe(500);
    expect(defaultBackoff(100)).toBe(10_000);
  });

  it("stores frames before sending, and deletes only acknowledged audio", async () => {
    const { connection, store, sockets, socket } = setup();
    await connection.push(0, new Uint8Array(FRAME_BYTES));
    await connection.connect();
    expect(socket).toHaveBeenCalledWith(
      "ws://ingest.test/ws/v1/record/recording?ticket=single%20use",
    );
    sockets[0]!.open();
    await settle();
    expect(sockets[0]!.frames()).toEqual([0]);
    expect(await store.count()).toBe(1);
    sockets[0]!.message({ type: "ack", seq: 0 });
    await settle();
    expect(await store.count()).toBe(0);
    expect(connection.ackedSeq).toBe(0);
  });

  it("reconnects with a fresh ticket and resends only the server's missing frames", async () => {
    vi.useFakeTimers();
    const { connection, store, ticket, sockets } = setup();
    for (let seq = 0; seq < 3; seq++) await connection.push(seq, new Uint8Array(FRAME_BYTES));
    await connection.connect();
    sockets[0]!.open();
    await settle();
    sockets[0]!.close(1006);
    await settle();
    expect(connection.state).toBe("reconnecting");
    await vi.advanceTimersByTimeAsync(500);
    sockets[1]!.open(2);
    await settle();
    expect(ticket).toHaveBeenCalledTimes(2);
    expect(sockets[1]!.frames()).toEqual([2]);
    expect(await store.count()).toBe(1);
    expect(connection.state).toBe("open");
  });

  it("waits for pending durable writes before sending stop", async () => {
    const { connection, store, sockets } = setup();
    await connection.connect();
    sockets[0]!.open();
    await settle();
    const gate = deferred();
    const put = store.put.bind(store);
    vi.spyOn(store, "put").mockImplementation(async (seq, frame) => {
      await gate.promise;
      await put(seq, frame);
    });
    const pushed = connection.push(0, new Uint8Array(FRAME_BYTES));
    const stopped = connection.stop(0);
    await settle();
    expect(sockets[0]!.controls().map((message) => message.type)).toEqual(["hello"]);
    gate.resolve();
    await pushed;
    await settle();
    expect(sockets[0]!.sent.slice(1).map((data) => typeof data)).toEqual(["object", "string"]);
    expect(sockets[0]!.controls().at(-1)).toEqual({ type: "stop", last_seq: 0 });
    sockets[0]!.message({ type: "stopped", duration_ms: 100, gaps: [] });
    await expect(stopped).resolves.toMatchObject({ duration_ms: 100 });
    expect(await store.count()).toBe(0);
    await expect(connection.stop(0)).resolves.toMatchObject({ type: "stopped" });
  });

  it("sends replay and newly captured audio before stop when stopping during hello", async () => {
    const { connection, store, sockets } = setup();
    await connection.push(0, new Uint8Array(FRAME_BYTES));
    const gate = deferred();
    const list = store.list.bind(store);
    vi.spyOn(store, "list").mockImplementationOnce(async (from, limit) => {
      await gate.promise;
      return list(from, limit);
    });
    await connection.connect();
    sockets[0]!.open();
    await settle();
    const pushed = connection.push(1, new Uint8Array(FRAME_BYTES));
    const stopped = connection.stop(1);
    expect(sockets[0]!.controls().some((message) => message.type === "stop")).toBe(false);
    gate.resolve();
    await pushed;
    await settle();
    expect(sockets[0]!.frames()).toEqual([0, 1]);
    expect(sockets[0]!.controls().filter((message) => message.type === "stop")).toHaveLength(1);
    expect(typeof sockets[0]!.sent.at(-1)).toBe("string");
    sockets[0]!.message({ type: "stopped", duration_ms: 200, gaps: [] });
    await stopped;
  });

  it("keeps stopping across a network loss and replays frames before retrying stop", async () => {
    vi.useFakeTimers();
    const { connection, sockets } = setup();
    await connection.push(0, new Uint8Array(FRAME_BYTES));
    await connection.connect();
    sockets[0]!.open();
    await settle();
    sockets[0]!.close(1006);
    const stopped = connection.stop(0);
    await vi.advanceTimersByTimeAsync(500);
    sockets[1]!.open();
    await settle();
    expect(sockets[1]!.frames()).toEqual([0]);
    expect(sockets[1]!.controls().at(-1)).toEqual({ type: "stop", last_seq: 0 });
    sockets[1]!.message({ type: "stopped", duration_ms: 100, gaps: [] });
    await stopped;
  });

  it("queues capture gaps until the socket handshake has completed", async () => {
    const { connection, sockets, onMessage } = setup();
    connection.captureGap(1000, 2500);
    await connection.connect();
    sockets[0]!.open();
    await settle();
    expect(sockets[0]!.controls().at(-1)).toEqual({
      type: "capture_gap",
      from_ms: 1000,
      to_ms: 2500,
    });
    sockets[0]!.message({ type: "partial", text: "Speech", start_ms: 0 });
    await settle();
    expect(onMessage).toHaveBeenLastCalledWith({ type: "partial", text: "Speech", start_ms: 0 });
  });

  it.each([CLOSE_ENDED, CLOSE_REPLACED, CLOSE_PROTOCOL])(
    "rejects a pending stop on terminal close %s",
    async (code) => {
      const { connection, store, sockets } = setup();
      await connection.push(0, new Uint8Array(FRAME_BYTES));
      await connection.connect();
      sockets[0]!.open();
      await settle();
      const stopped = connection.stop(0);
      const rejected = expect(stopped).rejects.toThrow("Recording connection ended");
      sockets[0]!.close(code);
      await rejected;
      expect(connection.state).toBe("failed");
      expect(await store.count()).toBe(1);
    },
  );

  it("fails safely on malformed messages and preserves buffered audio", async () => {
    const { connection, store, sockets } = setup();
    await connection.push(0, new Uint8Array(FRAME_BYTES));
    await connection.connect();
    sockets[0]!.open();
    await settle();
    sockets[0]!.onmessage?.({ data: "{" });
    await settle();
    expect(connection.state).toBe("failed");
    expect(await store.count()).toBe(1);
  });

  it("processes stopped before close even when a preceding ack is still committing", async () => {
    const { connection, store, sockets } = setup();
    await connection.connect();
    sockets[0]!.open();
    await settle();
    await connection.push(0, new Uint8Array(FRAME_BYTES));
    const stopped = connection.stop(0);
    await settle();
    const gate = deferred();
    const ack = store.ack.bind(store);
    vi.spyOn(store, "ack").mockImplementation(async (seq) => {
      await gate.promise;
      await ack(seq);
    });
    sockets[0]!.message({ type: "ack", seq: 0 });
    await settle();
    sockets[0]!.message({ type: "stopped", duration_ms: 100, gaps: [] });
    sockets[0]!.close();
    gate.resolve();
    await expect(stopped).resolves.toMatchObject({ type: "stopped" });
    expect(connection.state).toBe("stopped");
  });

  it("fails on a buffer write error without sending audio that was not saved", async () => {
    const { connection, store, sockets } = setup();
    await connection.connect();
    sockets[0]!.open();
    await settle();
    vi.spyOn(store, "put").mockRejectedValue(new Error("Storage full"));
    await expect(connection.push(0, new Uint8Array(FRAME_BYTES))).rejects.toThrow("Storage full");
    expect(sockets[0]!.frames()).toEqual([]);
    expect(connection.state).toBe("failed");
  });

  it.each([401, 403, 404, 409])(
    "stops retrying a permanent ticket rejection (%s) and rejects a pending stop",
    async (status) => {
      vi.useFakeTimers();
      const rejection = { status };
      const shouldRetryTicket = vi.fn((error: unknown) => error !== rejection);
      const { connection, store, ticket, sockets } = setup(new MemoryFrameStore(), {
        shouldRetryTicket,
      });
      await connection.push(0, new Uint8Array(FRAME_BYTES));
      await connection.connect();
      sockets[0]!.open();
      await settle();
      sockets[0]!.close(1006);
      await settle();
      ticket.mockRejectedValueOnce(rejection);
      const stopped = connection.stop(0);
      const rejected = expect(stopped).rejects.toThrow("ticket was rejected");
      await vi.advanceTimersByTimeAsync(500);
      await rejected;
      expect(shouldRetryTicket).toHaveBeenCalledWith(rejection);
      expect(connection.state).toBe("failed");
      expect(await store.count()).toBe(1);
      await vi.advanceTimersByTimeAsync(30_000);
      expect(ticket).toHaveBeenCalledTimes(2);
      expect(sockets).toHaveLength(1);
      await expect(connection.push(1, new Uint8Array(FRAME_BYTES))).rejects.toThrow();
    },
  );

  it("retries transient ticket errors and keeps audio buffered", async () => {
    vi.useFakeTimers();
    const { connection, ticket, store, sockets } = setup();
    ticket.mockRejectedValueOnce(new TypeError("Network unavailable"));
    await connection.push(0, new Uint8Array(FRAME_BYTES));
    await connection.connect();
    expect(connection.state).toBe("reconnecting");
    expect(await store.count()).toBe(1);
    await vi.advanceTimersByTimeAsync(500);
    sockets[0]!.open();
    await settle();
    expect(connection.state).toBe("open");
    expect(sockets[0]!.frames()).toEqual([0]);
  });

  it("keeps archival confirmation when removing the local buffer fails", async () => {
    const { connection, store, sockets, onMessage } = setup();
    await connection.connect();
    sockets[0]!.open();
    await settle();
    await connection.push(0, new Uint8Array(FRAME_BYTES));
    vi.spyOn(store, "clear").mockRejectedValue(new Error("IndexedDB unavailable"));
    const stopped = connection.stop(0);
    sockets[0]!.message({ type: "stopped", duration_ms: 100, gaps: [] });
    sockets[0]!.close();
    await expect(stopped).resolves.toMatchObject({ duration_ms: 100 });
    expect(connection.state).toBe("stopped");
    expect(onMessage).toHaveBeenLastCalledWith({ type: "stopped", duration_ms: 100, gaps: [] });
    expect(await store.count()).toBe(1);
  });

  it("rejects stop on disposal and refuses further capture", async () => {
    const { connection } = setup();
    const stopped = connection.stop(-1);
    const rejected = expect(stopped).rejects.toThrow("disposed");
    connection.dispose();
    await rejected;
    await expect(connection.push(0, new Uint8Array(FRAME_BYTES))).rejects.toThrow();
  });
});
