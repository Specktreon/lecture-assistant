"use client";

import type { StudyCard } from "@lecture-assistant/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { useSubmit } from "@/components/auth/use-submit";
import { NotFoundPanel } from "@/components/courses/shared";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth/session";
import { ApiError, isNotFound, useLecture } from "@/lib/courses";
import { studyKey, useStudyDeck } from "@/lib/materials";
import { problemCode } from "@/lib/problem";
import { useTrackOnce } from "@/lib/track";

const RATINGS = ["again", "hard", "good", "easy"] as const;
type Rating = (typeof RATINGS)[number];

function isDue(card: StudyCard, now: number): boolean {
  return !card.due_at || new Date(card.due_at).getTime() <= now;
}

/** /lectures/[id]/flashcards: study the published deck, due cards first (ADR 0027). */
export function StudyPage({ lectureId }: { lectureId: string }) {
  const t = useTranslations("study");
  const te = useTranslations("errors");
  const lecture = useLecture(lectureId);
  const deck = useStudyDeck(lectureId);
  useTrackOnce(
    "flashcards.opened",
    { lecture_id: lectureId, course_id: lecture.data?.course_id },
    lecture.isSuccess && deck.isSuccess,
  );

  if (lecture.isPending || deck.isPending) return <p role="status">{t("loading")}</p>;
  if (isNotFound(lecture.error)) return <NotFoundPanel />;
  const unpublished =
    deck.error instanceof ApiError && problemCode(deck.error.problem) === "materials-not-published";
  if (isNotFound(deck.error) && !unpublished) return <NotFoundPanel />;
  return (
    <div className="flex max-w-2xl flex-col gap-6">
      <header className="flex flex-col gap-2">
        <p className="text-sm">
          <Link href={`/lectures/${lectureId}/materials`} className="underline underline-offset-4">
            {lecture.data?.title ?? t("back")}
          </Link>
        </p>
        <h1 className="text-2xl font-semibold">{t("title")}</h1>
      </header>
      {deck.isError ? (
        unpublished ? (
          <Alert>{t("notPublished")}</Alert>
        ) : (
          <Alert tone="error">{te("generic")}</Alert>
        )
      ) : (
        <Session lectureId={lectureId} cards={deck.data.cards} />
      )}
    </div>
  );
}

function Session({ lectureId, cards }: { lectureId: string; cards: StudyCard[] }) {
  const t = useTranslations("study");
  const te = useTranslations("errors");
  const format = useFormatter();
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const { pending, error, run } = useSubmit();
  const [now] = useState(() => Date.now());
  const [all, setAll] = useState(false);
  const queue = all ? cards : cards.filter((card) => isDue(card, now));
  const [index, setIndex] = useState(0);
  const [shown, setShown] = useState(false);
  const [done, setDone] = useState(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const card = queue[index];

  useEffect(() => {
    if (index > 0) heading.current?.focus();
  }, [index]);

  if (cards.length === 0) return <p className="text-muted-foreground">{t("empty")}</p>;
  if (!card) {
    const next = cards
      .map((c) => c.due_at)
      .filter((due): due is string => Boolean(due))
      .sort()[0];
    return (
      <div className="flex flex-col gap-3">
        <p role="status">
          {done > 0 ? t("finished", { count: done }) : t("nothingDue")}
          {next &&
            ` ${t("nextDue", { date: format.dateTime(new Date(next), { dateStyle: "medium", timeStyle: "short" }) })}`}
        </p>
        <div className="flex flex-wrap gap-3">
          <Button
            variant="outline"
            onClick={() => {
              setAll(true);
              setIndex(0);
              setShown(false);
            }}
          >
            {t("practiseAll")}
          </Button>
          <Button
            variant="ghost"
            onClick={() => void queryClient.invalidateQueries({ queryKey: studyKey(lectureId) })}
          >
            {t("reload")}
          </Button>
        </div>
      </div>
    );
  }

  async function rate(rating: Rating) {
    const ok = await run(async () => {
      const { error: failure, response } = await client.POST(
        "/api/v1/lectures/{lecture_id}/flashcards/{card_id}/reviews",
        {
          params: { path: { lecture_id: lectureId, card_id: card!.id } },
          body: { rating },
        },
      );
      return response.ok ? undefined : (failure ?? {});
    });
    if (!ok) return;
    setDone((count) => count + 1);
    setShown(false);
    setIndex((current) => current + 1);
  }

  return (
    <section aria-labelledby="study-card" className="flex flex-col gap-4">
      <p className="text-sm text-muted-foreground" role="status">
        {t("progress", { current: index + 1, total: queue.length })}
      </p>
      <div className="flex min-h-48 flex-col gap-4 rounded-lg border p-6">
        <h2
          id="study-card"
          ref={heading}
          tabIndex={-1}
          className="text-xl font-medium outline-none"
        >
          {card.question}
        </h2>
        {shown ? (
          <p className="text-lg" aria-live="polite">
            {card.answer}
          </p>
        ) : (
          <Button className="self-start" onClick={() => setShown(true)}>
            {t("show")}
          </Button>
        )}
      </div>
      {shown && (
        <div role="group" aria-label={t("rate")} className="flex flex-wrap gap-2">
          {RATINGS.map((rating) => (
            <Button
              key={rating}
              variant={rating === "good" ? "default" : "outline"}
              disabled={pending}
              onClick={() => void rate(rating)}
            >
              {t(`rating.${rating}`)}
            </Button>
          ))}
        </div>
      )}
      {error && <Alert tone="error">{te(error)}</Alert>}
    </section>
  );
}
