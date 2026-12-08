import type { ApiClient, LiveState } from "@lecture-assistant/api-client";

import { decodeLiveEvent, type LiveEvent, type LiveSnapshot } from "./events";
import { readSse } from "./sse";

export type ViewerConnection = "connecting" | "connected" | "reconnecting" | "failed";

export class LiveHttpError extends Error {
  constructor(readonly status: number) {
    super(`Live request ${status}`);
  }
}

export interface LiveTransport {
  /** `lang` asks for translations into that language as well (ADR 0025). */
  open(
    cursor: string,
    signal: AbortSignal,
    lang?: string,
  ): Promise<{ stream?: ReadableStream<Uint8Array>; response: Response }>;
  snapshot(afterSeq: number, signal: AbortSignal, lang?: string): Promise<LiveState>;
}

/** Use the normal authenticated, generated client, including its token-refresh middleware. */
export function liveTransport(client: ApiClient, lectureId: string): LiveTransport {
  return {
    async open(cursor, signal, lang) {
      const { data, response } = await client.GET("/api/v1/lectures/{lecture_id}/live", {
        params: { path: { lecture_id: lectureId }, query: lang ? { lang } : {} },
        headers: cursor ? { "Last-Event-ID": cursor } : {},
        parseAs: "stream",
        signal,
      });
      return { stream: data ?? undefined, response };
    },
    async snapshot(afterSeq, signal, lang) {
      const { data, response } = await client.GET("/api/v1/lectures/{lecture_id}/live/state", {
        params: {
          path: { lecture_id: lectureId },
          query: { after_seq: afterSeq, ...(lang ? { lang } : {}) },
        },
        signal,
      });
      if (!data) throw new LiveHttpError(response.status);
      return data;
    },
  };
}

interface ReaderOptions {
  transport: LiveTransport;
  /** Language of the translations to receive; none means the original only. */
  language?: string;
  onEvent(event: LiveEvent): void;
  onConnection(state: ViewerConnection): void;
  backoff?: (attempt: number) => number;
  idleMs?: number;
}

export const liveBackoff = (attempt: number) =>
  Math.min(10_000, 500 * 2 ** Math.min(Math.max(attempt - 1, 0), 5));

function delay(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) {
      resolve();
      return;
    }
    const done = () => {
      clearTimeout(timer);
      signal.removeEventListener("abort", done);
      resolve();
    };
    const timer = setTimeout(done, ms);
    signal.addEventListener("abort", done, { once: true });
  });
}

/** One connection per mounted viewer, with durable DB catch-up between attempts. */
export class LiveReader {
  private readonly controller = new AbortController();
  private cursor = "";
  private afterSeq = -1;
  private readonly laterSeqs = new Set<number>();
  private sessionId: string | null = null;
  private started = false;
  private receivedSnapshot = false;

  constructor(private readonly options: ReaderOptions) {}

  start() {
    if (this.started) return;
    this.started = true;
    void this.run();
  }

  stop() {
    this.controller.abort();
  }

  private emit(event: LiveEvent) {
    if (this.controller.signal.aborted) return;
    if (event.type === "snapshot") {
      this.sessionId = event.data.session?.id ?? null;
      if (!this.receivedSnapshot) {
        // A fresh viewer intentionally starts with the latest snapshot, not all history.
        for (const line of event.data.segments) this.afterSeq = Math.max(this.afterSeq, line.seq);
        this.receivedSnapshot = true;
      } else {
        for (const line of event.data.segments) this.observeSeq(line.seq);
      }
    }
    if (event.type === "segment.final") this.observeSeq(event.data.seq);
    this.options.onEvent(event);
  }

  private observeSeq(seq: number) {
    if (seq <= this.afterSeq) return;
    this.laterSeqs.add(seq);
    while (this.laterSeqs.delete(this.afterSeq + 1)) this.afterSeq += 1;
  }

  private async reconcile(signal: AbortSignal, full = false) {
    let after = full ? -1 : this.afterSeq;
    for (;;) {
      const snapshot = await this.options.transport.snapshot(after, signal, this.options.language);
      this.emit({ type: "snapshot", data: snapshot });
      if (snapshot.segments.length < 500) return;
      const last = snapshot.segments[snapshot.segments.length - 1];
      if (!last || last.seq <= after) return;
      after = last.seq;
    }
  }

  private async receive(event: LiveEvent, signal: AbortSignal) {
    if (event.type === "reset") {
      this.cursor = "";
      await this.reconcile(signal, true);
      return;
    }
    const source =
      event.type === "status" || event.type === "segment.partial"
        ? event.data.session_id
        : event.type === "segment.final"
          ? event.data.recording_session_id
          : null;
    if (source && source !== this.sessionId) await this.reconcile(signal);
    this.emit(event);
    if ((event.type === "snapshot" || event.type === "segment.final") && this.laterSeqs.size > 0) {
      await this.reconcile(signal);
    }
  }

  private async run() {
    const signal = this.controller.signal;
    let attempts = 0;
    this.options.onConnection("connecting");
    while (!signal.aborted) {
      const attempt = new AbortController();
      const abort = () => attempt.abort();
      signal.addEventListener("abort", abort, { once: true });
      let timeout: ReturnType<typeof setTimeout> | undefined;
      let openedAt = 0;
      const activity = () => {
        clearTimeout(timeout);
        timeout = setTimeout(() => attempt.abort(), this.options.idleMs ?? 45_000);
      };
      try {
        activity();
        if (attempts > 0) await this.reconcile(attempt.signal);
        const { stream, response } = await this.options.transport.open(
          this.cursor,
          attempt.signal,
          this.options.language,
        );
        if (!response.ok) throw new LiveHttpError(response.status);
        if (!stream || !response.headers.get("content-type")?.includes("text/event-stream"))
          throw new Error("Live stream unavailable");
        openedAt = Date.now();
        this.options.onConnection("connected");
        await readSse(
          stream,
          attempt.signal,
          async (frame) => {
            const event = decodeLiveEvent(frame);
            if (event) await this.receive(event, attempt.signal);
          },
          (cursor) => {
            this.cursor = cursor;
          },
          activity,
        );
      } catch (error) {
        if (signal.aborted) return;
        if (error instanceof LiveHttpError && [401, 403, 404].includes(error.status)) {
          this.options.onConnection("failed");
          return;
        }
        // HTTP/Redis failures can still leave authoritative finals available in Postgres.
        if (!attempt.signal.aborted) {
          try {
            await this.reconcile(attempt.signal);
          } catch (failure) {
            if (failure instanceof LiveHttpError && [401, 403, 404].includes(failure.status)) {
              this.options.onConnection("failed");
              return;
            }
          }
        }
      } finally {
        clearTimeout(timeout);
        attempt.abort();
        signal.removeEventListener("abort", abort);
      }
      if (signal.aborted) return;
      if (openedAt && Date.now() - openedAt >= 10_000) attempts = 0;
      attempts += 1;
      this.options.onConnection("reconnecting");
      await delay((this.options.backoff ?? liveBackoff)(attempts), signal);
    }
  }
}

export type { LiveSnapshot };
