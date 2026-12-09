"use client";

import type { CardOut, MaterialsView } from "@lecture-assistant/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useId, useState } from "react";

import { useSubmit } from "@/components/auth/use-submit";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/session";
import { materialsKey } from "@/lib/materials";

import { Flag, Sources } from "./notes";

export function CardsPanel({
  lectureId,
  view,
  times,
}: {
  lectureId: string;
  view: MaterialsView;
  times: Map<number, number>;
}) {
  const t = useTranslations("materials");
  return (
    <div className="flex flex-col gap-4">
      {!view.can_edit && view.cards.length > 0 && (
        <Button asChild className="self-start">
          <Link href={`/lectures/${lectureId}/flashcards`}>{t("study")}</Link>
        </Button>
      )}
      {view.can_edit && <p className="text-sm text-muted-foreground">{t("cardsHelp")}</p>}
      {view.cards.length === 0 && <p className="text-muted-foreground">{t("noCards")}</p>}
      <ol className="flex flex-col gap-3">
        {view.cards.map((card) => (
          <CardItem key={card.id} lectureId={lectureId} card={card} view={view} times={times} />
        ))}
      </ol>
      {view.can_edit && <NewCard lectureId={lectureId} />}
    </div>
  );
}

function CardItem({
  lectureId,
  card,
  view,
  times,
}: {
  lectureId: string;
  card: CardOut;
  view: MaterialsView;
  times: Map<number, number>;
}) {
  const t = useTranslations("materials");
  const te = useTranslations("errors");
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const { pending, error, run } = useSubmit();
  const [editing, setEditing] = useState(false);
  const doubted =
    card.status === "pending" && (card.verdict === "partial" || card.verdict === "unsupported");

  async function update(body: { question?: string; answer?: string; status?: CardOut["status"] }) {
    const ok = await run(async () => {
      const { error: failure, response } = await client.PATCH(
        "/api/v1/lectures/{lecture_id}/flashcards/{card_id}",
        { params: { path: { lecture_id: lectureId, card_id: card.id } }, body },
      );
      return response.ok ? undefined : (failure ?? {});
    });
    await queryClient.invalidateQueries({ queryKey: materialsKey(lectureId) });
    return ok;
  }

  return (
    <li
      className={`flex flex-col gap-2 rounded-lg border p-3 ${doubted ? "border-l-4 border-l-status-draft" : ""} ${card.status === "rejected" ? "opacity-70" : ""}`}
    >
      {editing ? (
        <CardForm
          initial={card}
          pending={pending}
          onCancel={() => setEditing(false)}
          onSave={async (question, answer) => {
            if (await update({ question, answer })) setEditing(false);
          }}
        />
      ) : (
        <>
          <p className="font-medium">{card.question}</p>
          <p>
            {card.answer}
            <Sources lectureId={lectureId} sources={card.sources} times={times} />
          </p>
        </>
      )}
      {view.can_edit && !editing && (
        <>
          <p className="text-sm text-muted-foreground">{t(`cardStatus.${card.status}`)}</p>
          {doubted && <Flag item={card} />}
          <div className="flex flex-wrap gap-2">
            {card.status !== "approved" && (
              <Button
                variant="outline"
                disabled={pending}
                onClick={() => void update({ status: "approved" })}
              >
                {t("approve")}
              </Button>
            )}
            {card.status !== "rejected" && (
              <Button
                variant="outline"
                disabled={pending}
                onClick={() => void update({ status: "rejected" })}
              >
                {t("reject")}
              </Button>
            )}
            <Button variant="ghost" onClick={() => setEditing(true)}>
              {t("editCard")}
            </Button>
          </div>
        </>
      )}
      {error && <Alert tone="error">{te(error)}</Alert>}
    </li>
  );
}

function CardForm({
  initial,
  pending,
  onSave,
  onCancel,
}: {
  initial?: { question: string; answer: string };
  pending: boolean;
  onSave: (question: string, answer: string) => Promise<void>;
  onCancel?: () => void;
}) {
  const t = useTranslations("materials");
  const [question, setQuestion] = useState(initial?.question ?? "");
  const [answer, setAnswer] = useState(initial?.answer ?? "");
  const questionId = useId();
  const answerId = useId();
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        void onSave(question.trim(), answer.trim()).then(() => {
          if (!initial) {
            setQuestion("");
            setAnswer("");
          }
        });
      }}
    >
      <label htmlFor={questionId} className="text-sm font-medium">
        {t("question")}
      </label>
      <Textarea
        id={questionId}
        rows={2}
        maxLength={4000}
        required
        value={question}
        onChange={(event) => setQuestion(event.target.value)}
      />
      <label htmlFor={answerId} className="text-sm font-medium">
        {t("answer")}
      </label>
      <Textarea
        id={answerId}
        rows={2}
        maxLength={4000}
        required
        value={answer}
        onChange={(event) => setAnswer(event.target.value)}
      />
      <div className="flex gap-2">
        <Button type="submit" disabled={pending || !question.trim() || !answer.trim()}>
          {initial ? t("save") : t("addCard")}
        </Button>
        {onCancel && (
          <Button type="button" variant="outline" onClick={onCancel}>
            {t("cancel")}
          </Button>
        )}
      </div>
    </form>
  );
}

function NewCard({ lectureId }: { lectureId: string }) {
  const t = useTranslations("materials");
  const te = useTranslations("errors");
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const { pending, error, run } = useSubmit();
  return (
    <section aria-labelledby="new-card" className="flex flex-col gap-2 rounded-lg border p-3">
      <h3 id="new-card" className="font-medium">
        {t("newCard")}
      </h3>
      <CardForm
        pending={pending}
        onSave={async (question, answer) => {
          await run(async () => {
            const { error: failure, response } = await client.POST(
              "/api/v1/lectures/{lecture_id}/flashcards",
              { params: { path: { lecture_id: lectureId } }, body: { question, answer } },
            );
            return response.ok ? undefined : (failure ?? {});
          });
          await queryClient.invalidateQueries({ queryKey: materialsKey(lectureId) });
        }}
      />
      {error && <Alert tone="error">{te(error)}</Alert>}
    </section>
  );
}
