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
  /** Return false for permanent API failures such as an ended session or lost access. */
  shouldRetryTicket?: (error: unknown) => boolean;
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
  private connecting = false;
  private outgoing: Promise<void> = Promise.resolve();
  private incoming: Promise<void> = Promise.resolve();
  private stopSent = false;
  private stoppedMessage: (ServerMessage & { type: "stopped" }) | null = null;
  private stopping: Promise<ServerMessage & { type: "stopped" }> | null = null;
  private resolveStop?: (message: ServerMessage & { type: "stopped" }) => void;
  private rejectStop?: (error: Error) => void;

  constructor(private readonly options: ConnectionOptions) {}

  private setState(state: ConnectionState) {
    if (this.state === state) return;
    this.state = state;
    this.options.onState?.(state);
  }

  private isTerminal() {
    return this.disposed || this.state === "stopped" || this.state === "failed";
  }

  async connect(): Promise<void> {
    if (this.isTerminal() || this.connecting || this.socket) return;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.connecting = true;
    this.ready = false;
    let ticketReceived = false;
    try {
      const ticket = await this.options.ticket();
      ticketReceived = true;
      if (this.isTerminal()) return;
      const make = this.options.socket ?? ((url: string) => new WebSocket(url) as SocketLike);
      const base = ticket.ingestUrl.replace(/\/$/, "");
      const url = `${base}/ws/v1/record/${this.options.sessionId}?ticket=${encodeURIComponent(ticket.ticket)}`;
      const socket = make(url);
      socket.binaryType = "arraybuffer";
      this.socket = socket;
      this.stopSent = false;
      socket.onopen = () =>
        this.send(socket, JSON.stringify({ type: "hello", codec: "pcm16", rate: 16000 }));
      socket.onmessage = (event) => {
        if (typeof event.data !== "string") return;
        const data = event.data;
        this.incoming = this.incoming
          .then(async () => {
            if (socket !== this.socket) return;
            const message = JSON.parse(data) as ServerMessage;
            if (!message || typeof message !== "object" || typeof message.type !== "string") {
              throw new Error("Invalid recorder message");
            }
            await this.handle(socket, message);
          })
          .catch(() => this.fail(new Error("Recorder message could not be processed")));
      };
      socket.onerror = () => undefined; // onclose follows
      socket.onclose = (event) => {
        // The server sends stopped just before closing. A preceding IndexedDB ack
        // may still be in flight, so finish queued messages before handling close.
        void this.incoming.then(() => this.closed(socket, event.code));
      };
    } catch (error) {
      if (!ticketReceived && this.options.shouldRetryTicket?.(error) === false) {
        this.fail(new Error("Recording ticket was rejected"));
      } else {
        this.retry();
      }
    } finally {
      this.connecting = false;
    }
  }

  /** One queue orders durable writes, replay and stop, including across reconnects. */
  private enqueue(operation: () => Promise<void>): Promise<void> {
    const result = this.outgoing.then(operation);
    this.outgoing = result.catch(() => this.fail(new Error("Audio buffer could not be saved")));
    return result;
  }

  private async handle(socket: SocketLike, message: ServerMessage) {
    if (socket !== this.socket) return;
    switch (message.type) {
      case "hello_ack":
        await this.enqueue(async () => {
          await this.acked(message.next_seq - 1);
          if (socket !== this.socket || this.disposed || socket.readyState !== OPEN) return;
          await this.resend(socket, message.next_seq);
          if (socket !== this.socket || this.disposed || socket.readyState !== OPEN) return;
          this.attempts = 0;
          this.ready = true;
          while (this.pendingText.length) {
            if (!this.send(socket, this.pendingText[0]!)) return;
            this.pendingText.shift();
          }
          if (this.state !== "stopping") this.setState("open");
        });
        // Writes scheduled while replay was in flight must precede the stop signal.
        if (this.stopSeq !== null) void this.enqueue(async () => this.sendStop(socket));
        break;
      case "ack":
        await this.enqueue(() => this.acked(message.seq));
        break;
      case "stopped":
        this.stoppedMessage = message;
        this.setState("stopped");
        this.ready = false;
        await this.enqueue(async () => {
          // Archival is already confirmed. Failure to remove a local copy must not
          // turn that confirmation into a failed recording or a hanging stop.
          await this.options.store.clear().catch(() => undefined);
        });
        this.resolveStop?.(message);
        break;
      default:
        break;
    }
    this.options.onMessage?.(message);
  }

  private async acked(seq: number) {
    if (seq > this.ackedSeq) {
      await this.options.store.ack(seq);
      this.ackedSeq = seq;
    }
  }

  private async resend(socket: SocketLike, fromSeq: number) {
    let next = fromSeq;
    for (;;) {
      const batch = await this.options.store.list(next, RESEND_BATCH);
      if (batch.length === 0 || socket !== this.socket || socket.readyState !== OPEN) return;
      for (const [seq, frame] of batch) {
        if (!this.send(socket, encodeFrame(seq, frame))) return;
      }
      next = batch[batch.length - 1]![0] + 1;
    }
  }

  private closed(socket: SocketLike, code: number) {
    if (socket !== this.socket) return;
    this.socket = null;
    this.ready = false;
    if (this.state === "stopped" || this.disposed) return;
    if (code === CLOSE_ENDED || code === CLOSE_REPLACED || code === CLOSE_PROTOCOL) {
      this.fail(new Error("Recording connection ended"));
      return;
    }
    this.retry();
  }

  private retry() {
    if (this.disposed || this.state === "stopped" || this.state === "failed" || this.timer) return;
    if (this.state !== "stopping") this.setState("reconnecting");
    this.attempts += 1;
    const delay = (this.options.backoffMs ?? defaultBackoff)(this.attempts);
    this.timer = setTimeout(() => {
      this.timer = null;
      void this.connect();
    }, delay);
  }

  /** Store a new frame and send it when connected. */
  push(seq: number, frame: Uint8Array): Promise<void> {
    if (
      this.disposed ||
      this.stopSeq !== null ||
      this.state === "stopped" ||
      this.state === "failed"
    ) {
      return Promise.reject(new Error("Recording is no longer accepting audio"));
    }
    return this.enqueue(async () => {
      await this.options.store.put(seq, frame);
      const socket = this.socket;
      if (socket && this.ready) this.send(socket, encodeFrame(seq, frame));
    });
  }

  /** Tell the server that the phone lost audio for a while (timeline milliseconds). */
  captureGap(fromMs: number, toMs: number) {
    this.sendText(JSON.stringify({ type: "capture_gap", from_ms: fromMs, to_ms: toMs }));
  }

  private sendText(text: string) {
    const socket = this.socket;
    if (socket && this.ready && this.send(socket, text)) return;
    else this.pendingText.push(text);
  }

  /** Ask the server to finish once it has every frame up to `lastSeq`. */
  stop(lastSeq: number): Promise<ServerMessage & { type: "stopped" }> {
    if (this.stoppedMessage) return Promise.resolve(this.stoppedMessage);
    if (this.stopping) return this.stopping;
    if (this.disposed || this.state === "failed")
      return Promise.reject(new Error("Recording connection ended"));
    this.stopSeq = lastSeq;
    this.setState("stopping");
    this.stopping = new Promise((resolve, reject) => {
      this.resolveStop = resolve;
      this.rejectStop = reject;
    });
    void this.enqueue(async () => {
      if (this.socket) this.sendStop(this.socket);
    });
    return this.stopping;
  }

  private sendStop(socket: SocketLike) {
    if (!this.ready || this.stopSeq === null || this.stopSent) return;
    this.stopSent = this.send(socket, JSON.stringify({ type: "stop", last_seq: this.stopSeq }));
  }

  private send(socket: SocketLike, data: string | ArrayBuffer): boolean {
    if (socket !== this.socket || socket.readyState !== OPEN) return false;
    try {
      socket.send(data);
      return true;
    } catch {
      this.closed(socket, 1006);
      socket.close();
      return false;
    }
  }

  private fail(error: Error) {
    if (this.disposed) return;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.ready = false;
    this.setState("failed");
    this.rejectStop?.(error);
    const socket = this.socket;
    this.socket = null;
    socket?.close();
  }

  dispose() {
    this.disposed = true;
    if (this.timer) clearTimeout(this.timer);
    this.rejectStop?.(new Error("Recording connection was disposed"));
    const socket = this.socket;
    this.socket = null;
    socket?.close(1000);
  }
}
