"use client";

import type { MaterialsView, StudyDeck } from "@lecture-assistant/api-client";
import { useQuery } from "@tanstack/react-query";

import { useAuth } from "@/lib/auth/session";
import { unwrap } from "@/lib/courses";

const POLL_MS = 5000;

export const materialsKey = (lectureId: string) => ["lectures", lectureId, "materials"];
export const studyKey = (lectureId: string) => ["lectures", lectureId, "study"];

/** Generation is queued or running: the drafts will change by themselves. */
export function isGenerating(view: MaterialsView | undefined): boolean {
  const status = view?.generation?.status;
  return status === "pending" || status === "running";
}

/** Notes, summary and cards. Staff get drafts and polls while generation runs. */
export function useMaterials(lectureId: string) {
  const { client } = useAuth();
  return useQuery({
    queryKey: materialsKey(lectureId),
    queryFn: async (): Promise<MaterialsView> =>
      unwrap(
        client.GET("/api/v1/lectures/{lecture_id}/materials", {
          params: { path: { lecture_id: lectureId } },
        }),
      ),
    refetchInterval: (query) => (isGenerating(query.state.data) ? POLL_MS : false),
  });
}

export function useStudyDeck(lectureId: string) {
  const { client } = useAuth();
  return useQuery({
    queryKey: studyKey(lectureId),
    queryFn: async (): Promise<StudyDeck> =>
      unwrap(
        client.GET("/api/v1/lectures/{lecture_id}/flashcards/study", {
          params: { path: { lecture_id: lectureId } },
        }),
      ),
    // A session works on the deck as loaded; ratings must not reshuffle it.
    staleTime: Infinity,
  });
}

/** Link to a transcript line from a citation. */
export function lineHref(lectureId: string, seq: number): string {
  return `/lectures/${lectureId}/transcript#line-${seq}`;
}
