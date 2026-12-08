import { describe, expect, it } from "vitest";
import { liveSegment, liveSession, RECORDING_ID } from "@/test/live-fixtures";
import { decodeLiveEvent, initialTranscript, transcriptReducer } from "./events";

const snapshot = () =>
  transcriptReducer(initialTranscript, {
    type: "snapshot",
    data: { session: liveSession(), segments: [] },
  });
describe("live transcript ordering", () => {
  it("deduplicates replayed finals and merges out-of-order finals in global sequence", () => {
    let state = snapshot();
    for (const seq of [2, 0, 1, 2])
      state = transcriptReducer(state, { type: "segment.final", data: liveSegment(seq) });
    state = transcriptReducer(state, {
      type: "snapshot",
      data: { session: liveSession(), segments: [liveSegment(2)] },
    });
    expect(state.snapshot.segments.map((line) => line.seq)).toEqual([0, 1, 2]);
  });
  it("replaces partials and prevents a delayed partial from reviving finalized speech", () => {
    let state = snapshot();
    for (const text of ["Un", "Un espace"])
      state = transcriptReducer(state, {
        type: "segment.partial",
        data: { session_id: RECORDING_ID, pid: "p", start_ms: 0, text },
      });
    expect(state.partial?.text).toBe("Un espace");
    state = transcriptReducer(state, { type: "segment.final", data: liveSegment(0) });
    state = transcriptReducer(state, {
      type: "segment.partial",
      data: { session_id: RECORDING_ID, pid: "old", start_ms: 0, text: "Un" },
    });
    expect(state.partial).toBeNull();
  });
  it("separates source reconnect from viewer state and clears stale partials on pause/new session", () => {
    let state = snapshot();
    state = transcriptReducer(state, {
      type: "status",
      data: { session_id: RECORDING_ID, status: "reconnecting_source" },
    });
    state = transcriptReducer(state, {
      type: "snapshot",
      data: { session: liveSession(), segments: [] },
    });
    expect(state.source).toBe("reconnecting_source");
    state = transcriptReducer(state, {
      type: "segment.partial",
      data: { session_id: RECORDING_ID, pid: "backlog", start_ms: 0, text: "Backlog" },
    });
    state = transcriptReducer(state, { type: "segment.final", data: liveSegment(0) });
    expect(state.source).toBe("reconnecting_source");
    state = transcriptReducer(state, {
      type: "snapshot",
      data: { session: liveSession({ id: "next", status: "paused" }), segments: [liveSegment(0)] },
    });
    state = transcriptReducer(state, {
      type: "segment.partial",
      data: { session_id: RECORDING_ID, pid: "old", start_ms: 0, text: "Old recording" },
    });
    expect(state.source).toBe("paused");
    expect(state.partial).toBeNull();
  });
  it("ignores malformed/future events and accepts an empty waiting snapshot", () => {
    for (const [event, data] of [
      ["segment.final", '{"seq":1}'],
      ["snapshot", '{"session":{"id":"bad"},"segments":[]}'],
      ["future", "{}"],
      ["status", '{"session_id":"s","status":"invented"}'],
    ])
      expect(decodeLiveEvent({ event: event!, data: data!, id: "" })).toBeNull();
    expect(
      decodeLiveEvent({
        event: "snapshot",
        data: '{"session":null,"segments":[],"source_status":null}',
        id: "0-0",
      })?.type,
    ).toBe("snapshot");
  });
});

describe("live translations", () => {
  const frame = (event: string, data: unknown) => ({
    event,
    data: JSON.stringify(data),
    id: "1-0",
  });

  it("decodes translation events and rejects malformed ones", () => {
    expect(
      decodeLiveEvent(frame("translation", { seq_from: 0, seq_to: 1, lang: "ar", text: "نص" })),
    ).toEqual({ type: "translation", data: { seq_from: 0, seq_to: 1, lang: "ar", text: "نص" } });
    expect(
      decodeLiveEvent(frame("translation.failed", { seq_from: 2, seq_to: 2, lang: "en" })),
    ).toEqual({ type: "translation.failed", data: { seq_from: 2, seq_to: 2, lang: "en" } });
    expect(
      decodeLiveEvent(frame("translation", { seq_from: 3, seq_to: 1, lang: "ar", text: "x" })),
    ).toBeNull();
    expect(
      decodeLiveEvent(frame("translation", { seq_from: 0, seq_to: 1, lang: "ar" })),
    ).toBeNull();
  });

  it("keeps one translation per sentence and clears a failure once it arrives", () => {
    let state = snapshot();
    state = transcriptReducer(state, {
      type: "translation.failed",
      data: { seq_from: 0, seq_to: 0, lang: "en" },
    });
    state = transcriptReducer(state, {
      type: "translation.failed",
      data: { seq_from: 0, seq_to: 0, lang: "en" },
    });
    expect(state.failed).toEqual([0]);
    for (const seq of [4, 0, 4])
      state = transcriptReducer(state, {
        type: "translation",
        data: { seq_from: seq, seq_to: seq, lang: "en", text: `T${seq}` },
      });
    expect(state.translations.map((unit) => unit.seq_from)).toEqual([0, 4]);
    expect(state.failed).toEqual([]);
    state = transcriptReducer(state, {
      type: "snapshot",
      data: {
        session: liveSession(),
        segments: [],
        translations: [{ seq_from: 2, seq_to: 3, lang: "en", text: "T2" }],
      },
    });
    expect(state.translations.map((unit) => unit.seq_from)).toEqual([0, 2, 4]);
  });
});
