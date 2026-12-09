"use client";

import type { MaterialsView } from "@lecture-assistant/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import Link from "next/link";
import { Tabs } from "radix-ui";
import { useEffect, useState } from "react";

import { useSubmit } from "@/components/auth/use-submit";
import { NotFoundPanel } from "@/components/courses/shared";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth/session";
import { ApiError, isNotFound, useLecture } from "@/lib/courses";
import { isGenerating, materialsKey, useMaterials } from "@/lib/materials";
import { problemCode } from "@/lib/problem";
import { useReadingTime, useTrack } from "@/lib/track";
import { useTranscript } from "@/lib/transcripts";

import { CardsPanel } from "./cards";
import { NotesPanel, SummaryPanel } from "./notes";

/** /lectures/[id]/materials: teachers review and publish; students read published ones. */
export function MaterialsPage({ lectureId }: { lectureId: string }) {
  const t = useTranslations("materials");
  const te = useTranslations("errors");
  const lecture = useLecture(lectureId);
  const materials = useMaterials(lectureId);

  if (lecture.isPending || materials.isPending) return <p role="status">{t("loading")}</p>;
  if (isNotFound(lecture.error)) return <NotFoundPanel />;
  const unpublished =
    materials.error instanceof ApiError &&
    problemCode(materials.error.problem) === "materials-not-published";
  if (isNotFound(materials.error) && !unpublished) return <NotFoundPanel />;
  const header = lecture.data && (
    <header className="flex flex-col gap-2">
      <p className="text-sm">
        <Link href={`/lectures/${lectureId}`} className="underline underline-offset-4">
          {lecture.data.title}
        </Link>
      </p>
      <h1 className="text-2xl font-semibold">{t("title")}</h1>
    </header>
  );
  if (materials.isError || lecture.isError) {
    return (
      <div className="flex max-w-3xl flex-col gap-6">
        {header}
        {unpublished ? (
          <Alert>{t("notPublished")}</Alert>
        ) : (
          <Alert tone="error">{te("generic")}</Alert>
        )}
      </div>
    );
  }
  return (
    <div className="flex max-w-3xl flex-col gap-6">
      {header}
      <MaterialsBody
        lectureId={lectureId}
        courseId={lecture.data.course_id}
        view={materials.data}
      />
    </div>
  );
}

type Tab = "notes" | "summary" | "cards";
const TAB_EVENTS: Record<Tab, string> = {
  notes: "notes.opened",
  summary: "summary.viewed",
  cards: "flashcards.opened",
};

function MaterialsBody({
  lectureId,
  courseId,
  view,
}: {
  lectureId: string;
  courseId: string;
  view: MaterialsView;
}) {
  const t = useTranslations("materials");
  const [tab, setTab] = useState<Tab>("notes");
  const track = useTrack();
  const context = { lecture_id: lectureId, course_id: courseId };
  // Student engagement only: the teacher reviewing drafts is not reading them.
  const student = !view.can_edit;
  useEffect(() => {
    if (student) track(TAB_EVENTS[tab], {}, { lecture_id: lectureId, course_id: courseId });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per tab shown
  }, [student, tab, lectureId, courseId]);
  useReadingTime(context, student && tab === "notes");
  // Citations show the time of the line they point to, when the transcript is readable.
  const transcript = useTranscript(lectureId);
  const times = new Map((transcript.data?.segments ?? []).map((line) => [line.seq, line.start_ms]));
  const hasNotes = Boolean(view.notes?.content.sections.length);
  return (
    <>
      {view.can_edit && <ReviewBar lectureId={lectureId} view={view} />}
      {!hasNotes && !view.cards.length ? (
        <p className="text-muted-foreground">{isGenerating(view) ? t("generating") : t("empty")}</p>
      ) : (
        <Tabs.Root
          value={tab}
          onValueChange={(value) => setTab(value as Tab)}
          className="flex flex-col gap-4"
        >
          <Tabs.List aria-label={t("title")} className="flex gap-1 border-b">
            {(["notes", "summary", "cards"] as const).map((tab) => (
              <Tabs.Trigger
                key={tab}
                value={tab}
                className="-mb-px border-b-2 border-transparent px-3 py-2 text-sm font-medium text-muted-foreground focus-visible:outline-2 focus-visible:outline-ring data-[state=active]:border-primary data-[state=active]:text-foreground"
              >
                {t(`tabs.${tab}`)}
              </Tabs.Trigger>
            ))}
          </Tabs.List>
          <Tabs.Content
            value="notes"
            className="focus-visible:outline-2 focus-visible:outline-ring"
          >
            <NotesPanel lectureId={lectureId} view={view} times={times} />
          </Tabs.Content>
          <Tabs.Content
            value="summary"
            className="focus-visible:outline-2 focus-visible:outline-ring"
          >
            <SummaryPanel lectureId={lectureId} view={view} times={times} />
          </Tabs.Content>
          <Tabs.Content
            value="cards"
            className="focus-visible:outline-2 focus-visible:outline-ring"
          >
            <CardsPanel lectureId={lectureId} view={view} times={times} />
          </Tabs.Content>
        </Tabs.Root>
      )}
    </>
  );
}

function ReviewBar({ lectureId, view }: { lectureId: string; view: MaterialsView }) {
  const t = useTranslations("materials");
  const te = useTranslations("errors");
  const format = useFormatter();
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const { pending, error, run } = useSubmit();
  const path = { lecture_id: lectureId };
  const generation = view.generation?.status;

  async function act(action: "publish" | "unpublish" | "regenerate") {
    const ok = await run(async () => {
      const call =
        action === "publish"
          ? client.POST("/api/v1/lectures/{lecture_id}/materials/publish", { params: { path } })
          : action === "unpublish"
            ? client.POST("/api/v1/lectures/{lecture_id}/materials/unpublish", {
                params: { path },
              })
            : client.POST("/api/v1/lectures/{lecture_id}/materials/regenerate", {
                params: { path },
              });
      const { error: failure, response } = await call;
      return response.ok ? undefined : (failure ?? {});
    });
    if (ok) await queryClient.invalidateQueries({ queryKey: materialsKey(lectureId) });
  }

  return (
    <section aria-labelledby="materials-review" className="flex flex-col gap-3">
      <h2 id="materials-review" className="sr-only">
        {t("review")}
      </h2>
      <p className="text-sm text-muted-foreground">{t("aiDraft")}</p>
      {isGenerating(view) && <Alert>{t("generating")}</Alert>}
      {generation === "failed" && <Alert tone="error">{t("failed")}</Alert>}
      <p>
        {view.published_at
          ? t("published", {
              date: format.dateTime(new Date(view.published_at), {
                dateStyle: "medium",
                timeStyle: "short",
              }),
            })
          : t("draft")}
      </p>
      {view.flagged > 0 && (
        <p className="rounded-md border-l-4 border-status-draft bg-status-draft-bg px-3 py-2 text-sm text-status-draft">
          {t("flaggedCount", { count: view.flagged })}
        </p>
      )}
      <div className="flex flex-wrap gap-3">
        <Button
          disabled={pending || view.flagged > 0 || !view.notes}
          onClick={() => void act("publish")}
        >
          {view.published_at ? t("republish") : t("publish")}
        </Button>
        {view.published_at && (
          <Button variant="outline" disabled={pending} onClick={() => void act("unpublish")}>
            {t("unpublish")}
          </Button>
        )}
        <Button
          variant="outline"
          disabled={pending || isGenerating(view)}
          onClick={() => void act("regenerate")}
        >
          {t("regenerate")}
        </Button>
      </div>
      {error && <Alert tone="error">{te(error)}</Alert>}
    </section>
  );
}
