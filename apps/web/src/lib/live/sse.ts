/** Incremental SSE framing, including UTF-8/CRLF split across network chunks. */
export interface SseEvent {
  event: string;
  data: string;
  id: string;
}

const MAX_EVENT_CHARS = 2_000_000;

export class SseDecoder {
  lastId = "";
  private line = "";
  private data: string[] = [];
  private event = "";
  private size = 0;
  private skipLf = false;
  private first = true;

  constructor(private readonly onId?: (id: string) => void) {}

  push(text: string): SseEvent[] {
    const events: SseEvent[] = [];
    for (const char of text) {
      if (this.first) {
        this.first = false;
        if (char === "\uFEFF") continue;
      }
      if (this.skipLf && char === "\n") {
        this.skipLf = false;
        continue;
      }
      this.skipLf = false;
      if (char === "\r" || char === "\n") {
        this.finishLine(events);
        this.skipLf = char === "\r";
      } else {
        this.line += char;
        this.size += 1;
        if (this.size > MAX_EVENT_CHARS) throw new Error("SSE event is too large");
      }
    }
    return events;
  }

  private finishLine(events: SseEvent[]) {
    const line = this.line;
    this.line = "";
    if (line === "") {
      if (this.data.length)
        events.push({
          event: this.event || "message",
          data: this.data.join("\n"),
          id: this.lastId,
        });
      this.data = [];
      this.event = "";
      this.size = 0;
      return;
    }
    if (line.startsWith(":")) return;
    const colon = line.indexOf(":");
    const field = colon < 0 ? line : line.slice(0, colon);
    const raw = colon < 0 ? "" : line.slice(colon + 1);
    const value = raw.startsWith(" ") ? raw.slice(1) : raw;
    if (field === "data") this.data.push(value);
    if (field === "event") this.event = value;
    if (field === "id" && !value.includes("\0")) {
      this.lastId = value;
      this.onId?.(value);
    }
  }
}

export async function readSse(
  stream: ReadableStream<Uint8Array>,
  signal: AbortSignal,
  onEvent: (event: SseEvent) => void | Promise<void>,
  onId?: (id: string) => void,
  onActivity?: () => void,
): Promise<void> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  const framing = new SseDecoder();
  const abort = () => {
    void reader.cancel().catch(() => undefined);
  };
  signal.addEventListener("abort", abort, { once: true });
  try {
    while (!signal.aborted) {
      const { value, done } = await reader.read();
      if (done || signal.aborted) return;
      onActivity?.();
      for (const event of framing.push(decoder.decode(value, { stream: true }))) {
        if (signal.aborted) return;
        await onEvent(event);
        onId?.(event.id);
      }
    }
  } finally {
    signal.removeEventListener("abort", abort);
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
