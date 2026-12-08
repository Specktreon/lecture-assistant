"use client";

import type {
  CorrectedSegment,
  TranscriptSegmentOut,
  TranscriptView,
  WordOut,
} from "@lecture-assistant/api-client";
import { useQuery } from "@tanstack/react-query";

import { useAuth } from "@/lib/auth/session";
import { unwrap } from "@/lib/courses";
import { env } from "@/lib/env";

const PAGE = 1000;
const MAX_PAGES = 50;
const POLL_MS = 5000;
/** Words recognised with less confidence than this are underlined for review. */
export const LOW_CONFIDENCE = 0.5;

export const transcriptKey = (lectureId: string) => ["lectures", lectureId, "transcript"];

/** The whole current transcript (all pages). Polls while the final version is made. */
export function useTranscript(lectureId: string) {
  const { client } = useAuth();
  return useQuery({
    queryKey: transcriptKey(lectureId),
    queryFn: async (): Promise<TranscriptView> => {
      let view: TranscriptView | null = null;
      let afterSeq = -1;
      for (let page = 0; page < MAX_PAGES; page++) {
        const next = await unwrap(
          client.GET("/api/v1/lectures/{lecture_id}/transcript", {
            params: {
              path: { lecture_id: lectureId },
              query: { after_seq: afterSeq, limit: PAGE },
            },
          }),
        );
        view = view ? { ...next, segments: [...view.segments, ...next.segments] } : next;
        const last = next.segments.at(-1);
        if (!next.has_more || !last) break;
        afterSeq = last.seq;
      }
      return view!;
    },
    refetchInterval: (query) => (isProcessing(query.state.data) ? POLL_MS : false),
  });
}

export function isProcessing(view: TranscriptView | undefined): boolean {
  const status = view?.processing?.status;
  return status === "pending" || status === "running";
}

/** The view after a saved correction: new version id and the changed line. */
export function applyCorrection(view: TranscriptView, saved: CorrectedSegment): TranscriptView {
  return {
    ...view,
    transcript: saved.transcript,
    segments: view.segments.map((line) => (line.seq === saved.segment.seq ? saved.segment : line)),
  };
}

export function hasUncertainWords(segments: readonly TranscriptSegmentOut[]): boolean {
  return segments.some((line) => (line.words ?? []).some(isUncertain));
}

export function isUncertain(word: WordOut): boolean {
  return word.probability !== null && word.probability !== undefined
    ? word.probability < LOW_CONFIDENCE
    : false;
}

/** Signed audio paths are relative to the API. */
export function audioUrl(path: string): string {
  return new URL(path, env.apiBaseUrl).toString();
}

/** 1:02:03 style position in the recording. */
export function clock(ms: number): string {
  const seconds = Math.floor(ms / 1000);
  return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map((value) => String(value).padStart(2, "0"))
    .join(":");
}
