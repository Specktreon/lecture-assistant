"use client";

import type {
  CorrectedSegment,
  TranscriptSegmentOut,
  TranscriptView,
} from "@lecture-assistant/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import Link from "next/link";
import { Fragment, useEffect, useId, useRef, useState } from "react";

import { useSubmit } from "@/components/auth/use-submit";
import { NotFoundPanel, useLanguages } from "@/components/courses/shared";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/session";
import { ApiError, isNotFound, useLecture } from "@/lib/courses";
import { interlinear, sameLanguage } from "@/lib/live/interlinear";
import { useHideOriginal, useReadingLanguage } from "@/lib/live/reading";
import { problemCode } from "@/lib/problem";
import { useTrack, useTrackOnce } from "@/lib/track";
import {
  applyCorrection,
  audioUrl,
  clock,
  hasUncertainWords,
  isProcessing,
  isUncertain,
  transcriptKey,
  untranslatedLines,
  useTranscript,
} from "@/lib/transcripts";

/** /lectures/[id]/transcript: teachers review, correct and publish; students read. */
export function TranscriptPage({ lectureId }: { lectureId: string }) {
  const t = useTranslations("transcript");
  const te = useTranslations("errors");
  const lecture = useLecture(lectureId);
  const languages = useLanguages();
  const [chosen, setReading] = useReadingLanguage();
  const [hideOriginal, setHideOriginal] = useHideOriginal();
  const source = lecture.data?.source_language ?? "";
  const readable = (languages.data ?? []).filter(
    (item) => item.enabled_for_live && source && !sameLanguage(item.code, source),
  );
  const target = readable.find((item) => item.code === chosen) ?? null;
  const transcript = useTranscript(lectureId, target?.code);
  const track = useTrack();
  const context = { lecture_id: lectureId, course_id: lecture.data?.course_id };
  // Students reading the published transcript; staff reviewing it are not counted.
  useTrackOnce("transcript.viewed", context, transcript.isSuccess && !transcript.data.can_edit);
  const changeReading = (code: string) => {
    if (source) {
      track(
        "transcript.language_changed",
        { from: target?.code ?? source, to: code || source, context: "transcript" },
        context,
      );
    }
    setReading(code);
  };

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
      {readable.length > 0 && (
        <ReadingControls
          languages={readable}
          sourceName={languages.data?.find((item) => item.code === source)?.native_name ?? source}
          value={target?.code ?? ""}
          onChange={changeReading}
          hideOriginal={hideOriginal}
          onHideOriginal={target ? setHideOriginal : undefined}
        />
      )}
      {target && transcript.data.segments.length > 0 && (
        <TranslationStatus view={transcript.data} language={target.native_name} />
      )}
      <TranscriptBody
        lectureId={lectureId}
        view={transcript.data}
        reading={target ? { ...target, source, hideOriginal } : null}
      />
    </div>
  );
}

/** Says why some lines show no translation, instead of a silent mix of languages. */
function TranslationStatus({ view, language }: { view: TranscriptView; language: string }) {
  const t = useTranslations("transcript");
  const missing = untranslatedLines(view);
  if (view.translating) {
    return <Alert>{t("translating", { language })}</Alert>;
  }
  if (missing === 0) return null;
  return <Alert>{t("untranslated", { count: missing, language })}</Alert>;
}

interface Reading {
  code: string;
  rtl: boolean;
  source: string;
  hideOriginal: boolean;
}

function ReadingControls({
  languages,
  sourceName,
  value,
  onChange,
  hideOriginal,
  onHideOriginal,
}: {
  languages: { code: string; native_name: string }[];
  sourceName: string;
  value: string;
  onChange: (code: string) => void;
  hideOriginal: boolean;
  onHideOriginal?: (hide: boolean) => void;
}) {
  const t = useTranslations("live");
  const id = useId();
  return (
    <div className="flex flex-wrap gap-4">
      <label htmlFor={id} className="flex items-center gap-2 text-sm">
        {t("reading")}
        <Select id={id} value={value} onChange={(event) => onChange(event.target.value)}>
          <option value="">{t("original", { language: sourceName })}</option>
          {languages.map((item) => (
            <option key={item.code} value={item.code}>
              {item.native_name}
            </option>
          ))}
        </Select>
      </label>
      {onHideOriginal && (
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={hideOriginal}
            onChange={(event) => onHideOriginal(event.target.checked)}
            className="size-4 accent-primary"
          />
          {t("hideOriginal")}
        </label>
      )}
    </div>
  );
}

function TranscriptBody({
  lectureId,
  view,
  reading,
}: {
  lectureId: string;
  view: TranscriptView;
  reading: Reading | null;
}) {
  const t = useTranslations("transcript");
  const audio = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const recordings = new Map((view.recordings ?? []).map((r) => [r.recording_session_id, r]));
  const uncertain = view.can_edit && hasUncertainWords(view.segments);
  const hasLines = view.segments.length > 0;

  // A citation in the notes links to `#line-<seq>`: show and focus that line once loaded.
  useEffect(() => {
    if (!hasLines || !window.location.hash.startsWith("#line-")) return;
    const target = document.getElementById(window.location.hash.slice(1));
    target?.scrollIntoView({ block: "center" });
    target?.focus({ preventScroll: true });
  }, [hasLines]);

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
      {view.can_edit && <AudioRetention lectureId={lectureId} view={view} />}
      {uncertain && <p className="text-sm text-muted-foreground">{t("uncertainHelp")}</p>}
      {view.segments.length === 0 ? (
        <p className="text-muted-foreground">{t("empty")}</p>
      ) : (
        <ol className="flex flex-col gap-4">
          {interlinear(view.segments, reading ? (view.translations ?? []) : []).map((group) => {
            const lines = group.lines.map((line) => (
              <Line
                key={line.seq}
                line={line}
                lectureId={lectureId}
                view={view}
                muted={Boolean(group.translation)}
                canPlay={Boolean(
                  line.recording_session_id && recordings.has(line.recording_session_id),
                )}
                onPlay={() => play(line)}
                onSaved={() => setAnnouncement(t("saved"))}
              />
            ));
            if (!group.translation || !reading) return lines;
            return (
              <li key={group.lines[0]!.seq} className="flex flex-col gap-2">
                <p lang={reading.code} dir={reading.rtl ? "rtl" : "ltr"} className="text-lg">
                  {group.translation.text}
                </p>
                {!reading.hideOriginal && (
                  <ol lang={reading.source} className="flex flex-col gap-2">
                    {lines}
                  </ol>
                )}
              </li>
            );
          })}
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

/** When retention deletes the audio, and a way to delete it now (ADR 0029). */
function AudioRetention({ lectureId, view }: { lectureId: string; view: TranscriptView }) {
  const t = useTranslations("transcript");
  const te = useTranslations("errors");
  const format = useFormatter();
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const { pending, error, run } = useSubmit();
  const [confirming, setConfirming] = useState(false);
  const recordings = view.recordings ?? [];
  if (recordings.length === 0) {
    return view.audio_deleted ? (
      <p className="text-sm text-muted-foreground">{t("audioDeleted")}</p>
    ) : null;
  }
  const until = recordings
    .map((recording) => new Date(recording.delete_after))
    .reduce((first, date) => (date < first ? date : first));

  async function remove() {
    const ok = await run(async () => {
      const { error: failure, response } = await client.DELETE(
        "/api/v1/lectures/{lecture_id}/audio",
        { params: { path: { lecture_id: lectureId } } },
      );
      return response.ok ? undefined : (failure ?? {});
    });
    setConfirming(false);
    if (ok) await queryClient.invalidateQueries({ queryKey: transcriptKey(lectureId) });
  }

  return (
    <div className="flex flex-col gap-2">
      <p className="text-sm text-muted-foreground">
        {t("audioKept", { date: format.dateTime(until, { dateStyle: "long" }) })}
      </p>
      {confirming ? (
        <div
          className="flex flex-wrap items-center gap-2"
          role="group"
          aria-label={t("audioDelete")}
        >
          <span className="text-sm font-medium">{t("audioDeleteConfirm")}</span>
          <Button variant="destructive" disabled={pending} onClick={() => void remove()}>
            {t("audioDeleteYes")}
          </Button>
          <Button variant="ghost" onClick={() => setConfirming(false)}>
            {t("audioDeleteNo")}
          </Button>
        </div>
      ) : (
        <Button variant="outline" className="self-start" onClick={() => setConfirming(true)}>
          {t("audioDelete")}
        </Button>
      )}
      {error && <Alert tone="error">{te(error)}</Alert>}
    </div>
  );
}

function Line({
  line,
  lectureId,
  view,
  muted = false,
  canPlay,
  onPlay,
  onSaved,
}: {
  line: TranscriptSegmentOut;
  lectureId: string;
  view: TranscriptView;
  muted?: boolean;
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
      queryClient.setQueriesData<TranscriptView>(
        { queryKey: transcriptKey(lectureId) },
        (current) => (current ? applyCorrection(current, result) : current),
      );
      setDraft(null);
      onSaved();
    } else {
      // A newer version may exist (another tab or device): fetch it again.
      await queryClient.invalidateQueries({ queryKey: transcriptKey(lectureId) });
    }
  }

  return (
    <li
      id={`line-${line.seq}`}
      data-seq={line.seq}
      tabIndex={-1}
      className="flex scroll-mt-4 flex-col gap-1 rounded-md outline-none target:bg-status-draft-bg focus-visible:outline-2 focus-visible:outline-ring"
    >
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
        <p className={muted ? "text-sm text-muted-foreground" : undefined}>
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
