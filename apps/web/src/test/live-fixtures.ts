import type { RecordingSessionOut, SegmentOut } from "@lecture-assistant/api-client";
import { LECTURE_ID } from "./course-fixtures";

export const RECORDING_ID = "00000000-0000-4000-8000-000000000033";
export function liveSession(overrides: Partial<RecordingSessionOut> = {}): RecordingSessionOut {
  return {
    id: RECORDING_ID,
    lecture_id: LECTURE_ID,
    status: "live",
    started_at: "2026-12-08T10:00:00Z",
    ended_at: null,
    duration_ms: null,
    last_seq: 10,
    gaps: [],
    asr_provider: "replay",
    language: "fr",
    ...overrides,
  };
}
export function liveSegment(seq: number, overrides: Partial<SegmentOut> = {}): SegmentOut {
  return {
    seq,
    start_ms: seq * 1000,
    end_ms: (seq + 1) * 1000,
    text: `Sentence ${seq}.`,
    recording_session_id: RECORDING_ID,
    ...overrides,
  };
}
