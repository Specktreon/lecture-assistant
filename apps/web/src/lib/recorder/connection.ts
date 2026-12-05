/**
 * The recorder side of the ingest WebSocket (ADR 0016).
 *
 * Every frame is stored before it is sent and forgotten only when the server
 * acknowledges it. After a dropped connection the recorder fetches a new single-use
 * ticket, reconnects, and resends everything the server does not have yet.
 */

import type { FrameStore } from "./frame-store";

export type RecordingStatus = "live" | "paused" | "ended";
export type Gap = { from_ms: number; to_ms: number; kind: "network" | "capture" };

export type ServerMessage =
  | { type: "hello_ack"; next_seq: number; status: RecordingStatus }
  | { type: "ack"; seq: number }
  | { type: "status"; status: RecordingStatus }
  | { type: "partial"; text: string; start_ms: number }
  | { type: "final"; seq: number; text: string; start_ms: number; end_ms: number }
  | { type: "warning"; code: string }
  | { type: "stopped"; duration_ms: number; gaps: Gap[] };

export type ConnectionState =
  "connecting" | "open" | "reconnecting" | "stopping" | "stopped" | "failed";

/** The part of the browser WebSocket we use (tests pass a fake). */
export interface SocketLike {
  binaryType: string;
  readonly readyState: number;
  send(data: string | ArrayBuffer): void;
  close(code?: number): void;
  onopen: ((event: unknown) => void) | null;
  onmessage: ((event: { data: unknown }) => void) | null;
  onclose: ((event: { code: number }) => void) | null;
  onerror: ((event: unknown) => void) | null;
}

export type Ticket = { ticket: string; ingestUrl: string };

export interface ConnectionOptions {
  sessionId: string;
  store: FrameStore;
  /** A fresh single-use ticket (the first call may return the one from `start`). */
  ticket: () => Promise<Ticket>;
  socket?: (url: string) => SocketLike;
  onState?: (state: ConnectionState) => void;
  onMessage?: (message: ServerMessage) => void;
  /** Delay before reconnect attempt `n` (1-based). */
  backoffMs?: (attempt: number) => number;
}

export const CLOSE_BAD_TICKET = 4401;
export const CLOSE_REPLACED = 4409;
export const CLOSE_ENDED = 4410;
export const CLOSE_PROTOCOL = 4400;
const OPEN = 1;
const RESEND_BATCH = 300;

export function encodeFrame(seq: number, frame: Uint8Array): ArrayBuffer {
  const out = new Uint8Array(4 + frame.byteLength);
  new DataView(out.buffer).setUint32(0, seq, false);
  out.set(frame, 4);
  return out.buffer;
}

export function defaultBackoff(attempt: number): number {
  return Math.min(10_000, 500 * 2 ** Math.min(attempt - 1, 5));
}

export class RecorderConnection {
  state: ConnectionState = "connecting";
  /** Every frame up to here is safely stored on the server. */
  ackedSeq = -1;
  private socket: SocketLike | null = null;
  private ready = false; // hello_ack received on the current socket
  private attempts = 0;
  private stopSeq: number | null = null;
  private pendingText: string[] = [];
  private timer: ReturnType<typeof setTimeout> | null = null;
  private disposed = false;
  private stoppedWaiters: Array<(message: ServerMessage & { type: "stopped" }) => void> = [];

  constructor(private readonly options: ConnectionOptions) {}

  private setState(state: ConnectionState) {
    if (this.state === state) return;
    this.state = state;
    this.options.onState?.(state);
  }

  async connect(): Promise<void> {
    if (this.disposed) return;
    this.ready = false;
    let ticket: Ticket;
    try {
      ticket = await this.options.ticket();
    } catch {
      this.retry();
      return;
    }
    if (this.disposed) return;
    const make = this.options.socket ?? ((url: string) => new WebSocket(url) as SocketLike);
    const url = `${ticket.ingestUrl}/ws/v1/record/${this.options.sessionId}?ticket=${encodeURIComponent(ticket.ticket)}`;
    const socket = make(url);
    socket.binaryType = "arraybuffer";
    this.socket = socket;
    socket.onopen = () =>
      socket.send(JSON.stringify({ type: "hello", codec: "pcm16", rate: 16000 }));
    socket.onmessage = (event) => {
      if (typeof event.data !== "string") return;
      void this.handle(socket, JSON.parse(event.data) as ServerMessage);
    };
    socket.onerror = () => undefined; // onclose follows
    socket.onclose = (event) => this.closed(socket, event.code);
  }

  private async handle(socket: SocketLike, message: ServerMessage) {
    if (socket !== this.socket) return;
    switch (message.type) {
      case "hello_ack":
        await this.acked(message.next_seq - 1);
        this.attempts = 0;
        this.ready = true;
        if (this.state !== "stopping") this.setState("open");
        await this.resend(socket, message.next_seq);
        for (const text of this.pendingText.splice(0)) socket.send(text);
        if (this.stopSeq !== null) this.sendStop(socket);
        break;
      case "ack":
        await this.acked(message.seq);
        break;
      case "stopped":
        this.setState("stopped");
        await this.options.store.clear();
        for (const resolve of this.stoppedWaiters.splice(0)) resolve(message);
        break;
      default:
        break;
    }
    this.options.onMessage?.(message);
  }

  private async acked(seq: number) {
    if (seq > this.ackedSeq) {
      this.ackedSeq = seq;
      await this.options.store.ack(seq);
    }
  }

  private async resend(socket: SocketLike, fromSeq: number) {
    let next = fromSeq;
    for (;;) {
      const batch = await this.options.store.list(next, RESEND_BATCH);
      if (batch.length === 0 || socket !== this.socket || socket.readyState !== OPEN) return;
      for (const [seq, frame] of batch) socket.send(encodeFrame(seq, frame));
      next = batch[batch.length - 1][0] + 1;
    }
  }

  private closed(socket: SocketLike, code: number) {
    if (socket !== this.socket) return;
    this.socket = null;
    this.ready = false;
    if (this.state === "stopped" || this.disposed) return;
    if (code === CLOSE_ENDED || code === CLOSE_REPLACED || code === CLOSE_PROTOCOL) {
      this.setState("failed");
      return;
    }
    this.retry();
  }

  private retry() {
    if (this.disposed || this.state === "stopped") return;
    if (this.state !== "stopping") this.setState("reconnecting");
    this.attempts += 1;
    const delay = (this.options.backoffMs ?? defaultBackoff)(this.attempts);
    this.timer = setTimeout(() => void this.connect(), delay);
  }

  /** Store a new frame and send it when connected. */
  async push(seq: number, frame: Uint8Array): Promise<void> {
    await this.options.store.put(seq, frame);
    const socket = this.socket;
    if (socket && this.ready && socket.readyState === OPEN) socket.send(encodeFrame(seq, frame));
  }

  /** Tell the server that the phone lost audio for a while (timeline milliseconds). */
  captureGap(fromMs: number, toMs: number) {
    this.sendText(JSON.stringify({ type: "capture_gap", from_ms: fromMs, to_ms: toMs }));
  }

  private sendText(text: string) {
    const socket = this.socket;
    if (socket && this.ready && socket.readyState === OPEN) socket.send(text);
    else this.pendingText.push(text);
  }

  /** Ask the server to finish once it has every frame up to `lastSeq`. */
  stop(lastSeq: number): Promise<ServerMessage & { type: "stopped" }> {
    this.stopSeq = lastSeq;
    this.setState("stopping");
    const done = new Promise<ServerMessage & { type: "stopped" }>((resolve) =>
      this.stoppedWaiters.push(resolve),
    );
    const socket = this.socket;
    if (socket && this.ready && socket.readyState === OPEN) this.sendStop(socket);
    return done;
  }

  private sendStop(socket: SocketLike) {
    socket.send(JSON.stringify({ type: "stop", last_seq: this.stopSeq }));
  }

  dispose() {
    this.disposed = true;
    if (this.timer) clearTimeout(this.timer);
    const socket = this.socket;
    this.socket = null;
    socket?.close(1000);
  }
}
