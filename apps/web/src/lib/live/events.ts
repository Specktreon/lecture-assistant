import type { LiveSnapshot, SegmentOut } from "@lecture-assistant/api-client";

import type { SseEvent } from "./sse";

export type SourceStatus = "waiting" | "live" | "paused" | "ended" | "reconnecting_source";
export type { LiveSnapshot };
export type LiveEvent =
  | { type: "snapshot"; data: LiveSnapshot }
  | {
      type: "segment.partial";
      data: { session_id: string; pid: string; text: string; start_ms: number };
    }
  | { type: "segment.final"; data: SegmentOut }
  | { type: "status"; data: { session_id: string; status: Exclude<SourceStatus, "waiting"> } }
  | {
      type: "gap";
      data: { from_ms: number; to_ms: number; kind: "capture" | "network"; session_id?: string };
    }
  | { type: "reset"; data: { reason: string } }
  | { type: "heartbeat"; data: { t: string } };

const object = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null;
const milliseconds = (value: unknown): value is number =>
  typeof value === "number" && Number.isFinite(value) && value >= 0;
const sourceStatus = (value: unknown): value is Exclude<SourceStatus, "waiting"> =>
  ["live", "paused", "ended", "reconnecting_source"].includes(String(value));

function segment(value: unknown): value is SegmentOut {
  return (
    object(value) &&
    Number.isSafeInteger(value.seq) &&
    Number(value.seq) >= 0 &&
    typeof value.text === "string" &&
    milliseconds(value.start_ms) &&
    milliseconds(value.end_ms) &&
    value.end_ms >= value.start_ms &&
    (value.recording_session_id === null || typeof value.recording_session_id === "string")
  );
}

/** Ignore malformed or future event types without disturbing the current transcript. */
export function decodeLiveEvent(event: SseEvent): LiveEvent | null {
  let data: unknown;
  try {
    data = JSON.parse(event.data);
  } catch {
    return null;
  }
  if (!object(data)) return null;
  if (
    event.event === "snapshot" &&
    (data.session === null ||
      (object(data.session) &&
        typeof data.session.id === "string" &&
        ["live", "paused", "ended"].includes(String(data.session.status)) &&
        typeof data.session.asr_provider === "string" &&
        typeof data.session.language === "string" &&
        Array.isArray(data.session.gaps))) &&
    (data.source_status == null || sourceStatus(data.source_status)) &&
    Array.isArray(data.segments) &&
    data.segments.every(segment)
  )
    return { type: "snapshot", data: data as unknown as LiveSnapshot };
  if (event.event === "segment.final" && segment(data)) return { type: "segment.final", data };
  if (
    event.event === "segment.partial" &&
    typeof data.session_id === "string" &&
    typeof data.pid === "string" &&
    typeof data.text === "string" &&
    milliseconds(data.start_ms)
  )
    return {
      type: "segment.partial",
      data: {
        session_id: data.session_id,
        pid: data.pid,
        text: data.text,
        start_ms: data.start_ms,
      },
    };
  if (event.event === "status" && typeof data.session_id === "string" && sourceStatus(data.status))
    return { type: "status", data: { session_id: data.session_id, status: data.status } };
  if (
    event.event === "gap" &&
    milliseconds(data.from_ms) &&
    milliseconds(data.to_ms) &&
    data.to_ms >= data.from_ms &&
    (data.kind === "capture" || data.kind === "network")
  )
    return {
      type: "gap",
      data: {
        from_ms: data.from_ms,
        to_ms: data.to_ms,
        kind: data.kind,
        ...(typeof data.session_id === "string" ? { session_id: data.session_id } : {}),
      },
    };
  if (event.event === "reset" && typeof data.reason === "string")
    return { type: "reset", data: { reason: data.reason } };
  if (event.event === "heartbeat" && typeof data.t === "string")
    return { type: "heartbeat", data: { t: data.t } };
  return null;
}

export interface TranscriptState {
  initialized: boolean;
  snapshot: LiveSnapshot;
  source: SourceStatus;
  partial: Extract<LiveEvent, { type: "segment.partial" }>["data"] | null;
  hasGap: boolean;
}

export const initialTranscript: TranscriptState = {
  initialized: false,
  snapshot: { session: null, segments: [] },
  source: "waiting",
  partial: null,
  hasGap: false,
};

export function mergeSegments(previous: SegmentOut[], incoming: SegmentOut[]): SegmentOut[] {
  const bySeq = new Map(previous.map((line) => [line.seq, line]));
  incoming.forEach((line) => bySeq.set(line.seq, line));
  return [...bySeq.values()].sort((a, b) => a.seq - b.seq);
}

export function transcriptReducer(
  state: TranscriptState,
  event: LiveEvent | { type: "access_lost" },
): TranscriptState {
  switch (event.type) {
    case "access_lost":
      return initialTranscript;
    case "snapshot": {
      const changed = state.snapshot.session?.id !== event.data.session?.id;
      return {
        initialized: true,
        snapshot: {
          ...event.data,
          segments: mergeSegments(state.snapshot.segments, event.data.segments),
        },
        source:
          event.data.source_status ??
          (!changed &&
          state.source === "reconnecting_source" &&
          event.data.session?.status === "live"
            ? "reconnecting_source"
            : (event.data.session?.status ?? "waiting")),
        partial: changed || event.data.session?.status !== "live" ? null : state.partial,
        hasGap: state.hasGap || Boolean(event.data.session?.gaps.length),
      };
    }
    case "segment.partial":
      if (
        event.data.session_id !== state.snapshot.session?.id ||
        state.source === "paused" ||
        state.source === "ended" ||
        (state.partial && event.data.start_ms < state.partial.start_ms) ||
        state.snapshot.segments.some(
          (line) =>
            line.recording_session_id === event.data.session_id &&
            line.end_ms > event.data.start_ms,
        )
      )
        return state;
      return { ...state, partial: event.data };
    case "segment.final":
      return {
        ...state,
        snapshot: {
          ...state.snapshot,
          segments: mergeSegments(state.snapshot.segments, [event.data]),
        },
        partial:
          state.partial?.session_id === event.data.recording_session_id &&
          state.partial.start_ms <= event.data.end_ms
            ? null
            : state.partial,
      };
    case "status":
      if (event.data.session_id !== state.snapshot.session?.id) return state;
      return {
        ...state,
        source: event.data.status,
        partial: event.data.status === "live" ? state.partial : null,
      };
    case "gap":
      return { ...state, hasGap: true };
    default:
      return state;
  }
}
