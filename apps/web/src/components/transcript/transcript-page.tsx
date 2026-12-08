"use client";

import type {
  CorrectedSegment,
  TranscriptSegmentOut,
  TranscriptView,
} from "@lecture-assistant/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import Link from "next/link";
import { Fragment, useId, useRef, useState } from "react";

import { useSubmit } from "@/components/auth/use-submit";
import { NotFoundPanel } from "@/components/courses/shared";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth/session";
import { ApiError, isNotFound, useLecture } from "@/lib/courses";
import { problemCode } from "@/lib/problem";
import {
  applyCorrection,
  audioUrl,
  clock,
  hasUncertainWords,
  isProcessing,
  isUncertain,
  transcriptKey,
  useTranscript,
} from "@/lib/transcripts";

/** /lectures/[id]/transcript: teachers review, correct and publish; students read. */
export function TranscriptPage({ lectureId }: { lectureId: string }) {
  const t = useTranslations("transcript");
  const te = useTranslations("errors");
  const lecture = useLecture(lectureId);
  const transcript = useTranscript(lectureId);

  if (lecture.isPending || transcript.isPending) return <p role="status">{t("loading")}</p>;
  if (isNotFound(lecture.error)) return <NotFoundPanel />;
  if (transcript.error instanceof ApiError && transcript.error.status === 404) {
    if (problemCode(transcript.error.problem) !== "transcript-not-published") {
      return <NotFoundPanel />;
    }
  }
  const l = lecture.data;
  const header = l && (
    <header className="flex flex-col gap-2">
      <p className="text-sm">
        <Link href={`/lectures/${lectureId}`} className="underline underline-offset-4">
          {l.title}
        </Link>
      </p>
      <h1 className="text-2xl font-semibold">{t("title")}</h1>
    </header>
  );
  if (transcript.isError) {
    const unpublished = problemCode((transcript.error as ApiError).problem);
    return (
      <div className="flex max-w-3xl flex-col gap-6">
        {header}
        {unpublished === "transcript-not-published" ? (
          <Alert>{t("notPublished")}</Alert>
        ) : (
          <Alert tone="error">{te("generic")}</Alert>
        )}
      </div>
    );
  }
  if (lecture.isError) return <Alert tone="error">{te("generic")}</Alert>;
  return (
    <div className="flex max-w-3xl flex-col gap-6">
      {header}
      <TranscriptBody lectureId={lectureId} view={transcript.data} />
    </div>
  );
}

function TranscriptBody({ lectureId, view }: { lectureId: string; view: TranscriptView }) {
  const t = useTranslations("transcript");
  const audio = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const recordings = new Map((view.recordings ?? []).map((r) => [r.recording_session_id, r]));
  const uncertain = view.can_edit && hasUncertainWords(view.segments);

  function play(line: TranscriptSegmentOut) {
    const recording = line.recording_session_id
      ? recordings.get(line.recording_session_id)
      : undefined;
    const element = audio.current;
    if (!recording || !element) return;
    if (playing !== recording.id) {
      element.src = audioUrl(recording.url);
      setPlaying(recording.id);
    }
    element.currentTime = line.start_ms / 1000;
    void element.play()?.catch(() => undefined);
  }

  return (
    <>
      {view.can_edit && <ReviewBar lectureId={lectureId} view={view} />}
      {view.can_edit && (view.recordings ?? []).length > 0 && (
        // Captions are the transcript below; the player only seeks within the recording.
        <audio ref={audio} controls preload="none" className="w-full" aria-label={t("player")} />
      )}
      {uncertain && <p className="text-sm text-muted-foreground">{t("uncertainHelp")}</p>}
      {view.segments.length === 0 ? (
        <p className="text-muted-foreground">{t("empty")}</p>
      ) : (
        <ol className="flex flex-col gap-4">
          {view.segments.map((line) => (
            <Line
              key={line.seq}
              line={line}
              lectureId={lectureId}
              view={view}
              canPlay={Boolean(
                line.recording_session_id && recordings.has(line.recording_session_id),
              )}
              onPlay={() => play(line)}
              onSaved={() => setAnnouncement(t("saved"))}
            />
          ))}
        </ol>
      )}
      <p className="sr-only" role="status" aria-live="polite" aria-atomic="true">
        {announcement}
      </p>
    </>
  );
}

function ReviewBar({ lectureId, view }: { lectureId: string; view: TranscriptView }) {
  const t = useTranslations("transcript");
  const te = useTranslations("errors");
  const format = useFormatter();
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const { pending, error, run } = useSubmit();
  const path = { lecture_id: lectureId };
  const processing = view.processing?.status;

  async function act(action: "publish" | "unpublish" | "reprocess") {
    const ok = await run(async () => {
      const call =
        action === "publish"
          ? client.POST("/api/v1/lectures/{lecture_id}/transcript/publish", { params: { path } })
          : action === "unpublish"
            ? client.POST("/api/v1/lectures/{lecture_id}/transcript/unpublish", {
                params: { path },
              })
            : client.POST("/api/v1/lectures/{lecture_id}/transcript/reprocess", {
                params: { path },
              });
      const { error: failure, response } = await call;
      return response.ok ? undefined : (failure ?? {});
    });
    if (ok) await queryClient.invalidateQueries({ queryKey: transcriptKey(lectureId) });
  }

  return (
    <section aria-labelledby="review-heading" className="flex flex-col gap-3">
      <h2 id="review-heading" className="sr-only">
        {t("review")}
      </h2>
      {view.transcript && (
        <p className="text-sm text-muted-foreground">
          {t("version", { kind: view.transcript.kind, version: view.transcript.version })}
        </p>
      )}
      {isProcessing(view) && <Alert>{t("processing")}</Alert>}
      {processing === "failed" && <Alert tone="error">{t("failed")}</Alert>}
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
      <div className="flex flex-wrap gap-3">
        {view.published_at ? (
          <Button variant="outline" disabled={pending} onClick={() => void act("unpublish")}>
            {t("unpublish")}
          </Button>
        ) : (
          <Button
            disabled={pending || view.segments.length === 0}
            onClick={() => void act("publish")}
          >
            {t("publish")}
          </Button>
        )}
        {(processing === "failed" || processing === "succeeded") && (
          <Button variant="outline" disabled={pending} onClick={() => void act("reprocess")}>
            {t("reprocess")}
          </Button>
        )}
      </div>
      {error && <Alert tone="error">{te(error)}</Alert>}
    </section>
  );
}

function Line({
  line,
  lectureId,
  view,
  canPlay,
  onPlay,
  onSaved,
}: {
  line: TranscriptSegmentOut;
  lectureId: string;
  view: TranscriptView;
  canPlay: boolean;
  onPlay: () => void;
  onSaved: () => void;
}) {
  const t = useTranslations("transcript");
  const te = useTranslations("errors");
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const { pending, error, run } = useSubmit();
  const [draft, setDraft] = useState<string | null>(null);
  const fieldId = useId();
  const time = clock(line.start_ms);

  async function save() {
    if (draft === null || !view.transcript) return;
    let saved: CorrectedSegment | undefined;
    const ok = await run(async () => {
      const { data, error: failure } = await client.PATCH(
        "/api/v1/lectures/{lecture_id}/transcript/segments/{seq}",
        {
          params: { path: { lecture_id: lectureId, seq: line.seq } },
          body: { transcript_id: view.transcript!.id, text: draft },
        },
      );
      saved = data;
      return data ? undefined : (failure ?? {});
    });
    if (ok && saved) {
      const result = saved;
      queryClient.setQueryData<TranscriptView>(transcriptKey(lectureId), (current) =>
        current ? applyCorrection(current, result) : current,
      );
      setDraft(null);
      onSaved();
    } else {
      // A newer version may exist (another tab or device): fetch it again.
      await queryClient.invalidateQueries({ queryKey: transcriptKey(lectureId) });
    }
  }

  return (
    <li data-seq={line.seq} className="flex flex-col gap-1">
      <div className="flex items-center gap-2">
        {canPlay ? (
          <Button
            variant="ghost"
            className="h-7 px-2 font-mono text-xs"
            aria-label={t("play", { time })}
            onClick={onPlay}
          >
            ▶ {time}
          </Button>
        ) : (
          <time className="font-mono text-xs text-muted-foreground">{time}</time>
        )}
        {view.can_edit && draft === null && (
          <Button
            variant="ghost"
            className="h-7 px-2 text-xs"
            aria-label={t("edit", { time })}
            onClick={() => setDraft(line.text)}
          >
            {t("editShort")}
          </Button>
        )}
      </div>
      {draft === null ? (
        <p>
          <LineText line={line} />
        </p>
      ) : (
        <form
          className="flex flex-col gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            void save();
          }}
        >
          <label htmlFor={fieldId} className="sr-only">
            {t("lineLabel", { time })}
          </label>
          <textarea
            id={fieldId}
            value={draft}
            maxLength={2000}
            rows={Math.min(6, Math.max(2, Math.ceil(draft.length / 80)))}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Escape") setDraft(null);
            }}
            className="rounded-md border border-input bg-background px-3 py-2 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            // The teacher chose to edit this line: move focus into it.
            autoFocus
          />
          <div className="flex gap-2">
            <Button type="submit" disabled={pending || draft.trim() === ""}>
              {t("save")}
            </Button>
            <Button type="button" variant="outline" onClick={() => setDraft(null)}>
              {t("cancel")}
            </Button>
          </div>
          {error && <Alert tone="error">{te(error)}</Alert>}
        </form>
      )}
    </li>
  );
}

function LineText({ line }: { line: TranscriptSegmentOut }) {
  const t = useTranslations("transcript");
  if (!(line.words ?? []).some(isUncertain)) return <>{line.text}</>;
  return (
    <>
      {(line.words ?? []).map((word, index) => (
        <Fragment key={index}>
          {index > 0 && " "}
          {isUncertain(word) ? (
            <span className="underline decoration-status-draft decoration-wavy underline-offset-4">
              {word.text.trim()}
              <span className="sr-only"> ({t("uncertainWord")})</span>
            </span>
          ) : (
            word.text.trim()
          )}
        </Fragment>
      ))}
    </>
  );
}
