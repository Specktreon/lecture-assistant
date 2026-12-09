"use client";

import { useTranslations } from "next-intl";
import Link from "next/link";
import { useEffect, useId, useReducer, useRef, useState } from "react";

import { NotFoundPanel, useLanguages } from "@/components/courses/shared";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";
import type { Analytics } from "@/lib/analytics";
import { useAnalytics } from "@/lib/analytics-context";
import { useAuth } from "@/lib/auth/session";
import { isNotFound, useLecture } from "@/lib/courses";
import { initialTranscript, transcriptReducer } from "@/lib/live/events";
import { liveAccountKey } from "@/lib/live/identity";
import { interlinear, sameLanguage } from "@/lib/live/interlinear";
import { useHideOriginal, useReadingLanguage } from "@/lib/live/reading";
import {
  LiveReader,
  liveTransport,
  type LiveTransport,
  type ViewerConnection,
} from "@/lib/live/reader";

export function LiveLecturePage({
  lectureId,
  transport,
}: {
  lectureId: string;
  transport?: LiveTransport;
}) {
  const t = useTranslations("live");
  const te = useTranslations("errors");
  const lecture = useLecture(lectureId);
  const { session } = useAuth();
  const analytics = useAnalytics();
  if (!session) return <p role="status">{t("loading")}</p>;
  if (!lecture.data && isNotFound(lecture.error)) return <NotFoundPanel />;
  if (!lecture.data && lecture.isError) return <Alert tone="error">{te("generic")}</Alert>;
  if (!lecture.data) return <p role="status">{t("loading")}</p>;
  if (lecture.data.status === "archived") return <NotFoundPanel showJoin={false} />;
  return (
    <LiveView
      key={JSON.stringify([lectureId, liveAccountKey(session.accessToken)])}
      lectureId={lectureId}
      title={lecture.data.title}
      courseId={lecture.data.course_id}
      language={lecture.data.source_language}
      analytics={analytics}
      transport={transport}
    />
  );
}

function recordingTime(ms: number): string {
  const seconds = Math.floor(ms / 1000);
  return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map((value) => String(value).padStart(2, "0"))
    .join(":");
}

function useLiveActivity(
  analytics: Analytics,
  lectureId: string,
  courseId: string,
  language: string,
  enabled: boolean,
) {
  useEffect(() => {
    if (!enabled) return;
    const context = { lecture_id: lectureId, course_id: courseId };
    let visibleFrom: number | null =
      document.visibilityState === "visible" ? performance.now() : null;
    let visibleMs = 0;
    let left = false;
    analytics.track("live.joined", { language }, context);
    const collect = () => {
      const now = performance.now();
      if (visibleFrom !== null) visibleMs += Math.max(0, now - visibleFrom);
      visibleFrom = document.visibilityState === "visible" ? now : null;
    };
    const heartbeat = () => {
      if (left) return;
      collect();
      const seconds = Math.floor(visibleMs / 1000);
      if (seconds > 0) {
        analytics.track("live.heartbeat", { language, visible_s: Math.min(120, seconds) }, context);
        visibleMs %= 1000;
      }
    };
    const finish = () => {
      if (left) return;
      heartbeat();
      analytics.track("live.left", { language }, context);
      left = true;
    };
    const hide = () => {
      finish();
      analytics.flushWithBeacon();
    };
    const show = () => {
      if (!left) return;
      left = false;
      visibleFrom = document.visibilityState === "visible" ? performance.now() : null;
      analytics.track("live.joined", { language }, context);
    };
    const interval = setInterval(heartbeat, 60_000);
    document.addEventListener("visibilitychange", collect);
    window.addEventListener("pagehide", hide);
    window.addEventListener("pageshow", show);
    return () => {
      clearInterval(interval);
      document.removeEventListener("visibilitychange", collect);
      window.removeEventListener("pagehide", hide);
      window.removeEventListener("pageshow", show);
      finish();
    };
  }, [analytics, lectureId, courseId, language, enabled]);
}

function LiveView({
  lectureId,
  title,
  courseId,
  language,
  analytics,
  transport,
}: {
  lectureId: string;
  title: string;
  courseId: string;
  language: string;
  analytics: Analytics;
  transport?: LiveTransport;
}) {
  const t = useTranslations("live");
  const { client } = useAuth();
  const [transcript, dispatch] = useReducer(transcriptReducer, initialTranscript);
  const [connection, setConnection] = useState<ViewerConnection>("connecting");
  const [font, setFont] = useState("large");
  const [spacing, setSpacing] = useState("roomy");
  const [following, setFollowing] = useState(true);
  const [announcement, setAnnouncement] = useState("");
  const region = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const knownFinals = useRef<Set<number> | null>(null);
  const announcementTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingAnnouncement = useRef<string[]>([]);
  const fontId = useId();
  const spacingId = useId();
  const readingId = useId();
  const languages = useLanguages();
  const sourceLanguage = transcript.snapshot.session?.language ?? language;
  const languageName =
    languages.data?.find((item) => item.code === sourceLanguage)?.native_name ?? sourceLanguage;
  const [chosen, setReading] = useReadingLanguage();
  const [hideOriginal, setHideOriginal] = useHideOriginal();
  const readable = (languages.data ?? []).filter(
    (item) => item.enabled_for_live && !sameLanguage(item.code, sourceLanguage),
  );
  const target = readable.find((item) => item.code === chosen) ?? null;
  const reading = target?.code;
  useLiveActivity(analytics, lectureId, courseId, sourceLanguage, connection !== "failed");

  useEffect(() => {
    const reader = new LiveReader({
      transport: transport ?? liveTransport(client, lectureId),
      language: reading,
      onEvent: dispatch,
      onConnection(value) {
        setConnection(value);
        if (value === "failed") {
          dispatch({ type: "access_lost" });
          if (announcementTimer.current) clearTimeout(announcementTimer.current);
          announcementTimer.current = null;
          pendingAnnouncement.current = [];
          setAnnouncement("");
        }
      },
    });
    reader.start();
    return () => {
      reader.stop();
      dispatch({ type: "access_lost" });
    };
  }, [client, lectureId, transport, reading]);

  useEffect(() => {
    if (follow.current && region.current) region.current.scrollTop = region.current.scrollHeight;
  }, [transcript.snapshot.segments, transcript.partial]);

  useEffect(() => {
    if (!transcript.initialized) return;
    if (!knownFinals.current) {
      knownFinals.current = new Set(transcript.snapshot.segments.map((line) => line.seq));
      return;
    }
    for (const line of transcript.snapshot.segments) {
      if (!knownFinals.current.has(line.seq)) {
        knownFinals.current.add(line.seq);
        pendingAnnouncement.current.push(line.text);
      }
    }
    if (pendingAnnouncement.current.length && !announcementTimer.current) {
      announcementTimer.current = setTimeout(() => {
        setAnnouncement(pendingAnnouncement.current.slice(-3).join(" "));
        pendingAnnouncement.current = [];
        announcementTimer.current = null;
      }, 5000);
    }
  }, [transcript.initialized, transcript.snapshot.segments]);

  useEffect(
    () => () => {
      if (announcementTimer.current) clearTimeout(announcementTimer.current);
    },
    [],
  );

  const textClass = font === "normal" ? "text-base" : font === "large" ? "text-xl" : "text-2xl";
  const spacingClass =
    spacing === "compact"
      ? "leading-normal"
      : spacing === "roomy"
        ? "leading-relaxed"
        : "leading-loose";
  return (
    <div className="flex max-w-4xl flex-col gap-5">
      <header className="flex flex-col gap-2">
        <Link href={`/lectures/${lectureId}`} className="text-sm underline underline-offset-4">
          {t("back")}
        </Link>
        <h1 className="text-2xl font-semibold">{t("title")}</h1>
        <p className="text-lg">{title}</p>
        <p className="text-sm font-semibold">{t("unreviewed")}</p>
        <p className="text-sm text-muted-foreground">
          {t("spokenLanguage", { language: languageName })}
        </p>
      </header>
      {transcript.snapshot.session?.asr_provider === "replay" && <Alert>{t("demo")}</Alert>}
      <div className="flex flex-col gap-1">
        {connection !== "failed" && <p role="status">{t(`source.${transcript.source}`)}</p>}
        {connection === "failed" ? (
          <Alert tone="error">{t("connection.failed")}</Alert>
        ) : (
          <p role="status" className="text-sm text-muted-foreground">
            {t(`connection.${connection}`)}
          </p>
        )}
      </div>
      {transcript.hasGap && <Alert>{t("gap")}</Alert>}
      <div className="flex flex-wrap gap-4">
        <label htmlFor={readingId} className="flex items-center gap-2 text-sm">
          {t("reading")}
          <Select
            id={readingId}
            value={reading ?? ""}
            onChange={(event) => {
              analytics.track(
                "transcript.language_changed",
                {
                  from: reading ?? sourceLanguage,
                  to: event.target.value || sourceLanguage,
                  context: "live",
                },
                { lecture_id: lectureId, course_id: courseId },
              );
              setReading(event.target.value);
            }}
          >
            <option value="">{t("original", { language: languageName })}</option>
            {readable.map((item) => (
              <option key={item.code} value={item.code}>
                {item.native_name}
              </option>
            ))}
          </Select>
        </label>
        {target && (
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={hideOriginal}
              onChange={(event) => setHideOriginal(event.target.checked)}
              className="size-4 accent-primary"
            />
            {t("hideOriginal")}
          </label>
        )}
        <label htmlFor={fontId} className="flex items-center gap-2 text-sm">
          {t("fontSize")}
          <Select id={fontId} value={font} onChange={(event) => setFont(event.target.value)}>
            <option value="normal">{t("font.normal")}</option>
            <option value="large">{t("font.large")}</option>
            <option value="largest">{t("font.largest")}</option>
          </Select>
        </label>
        <label htmlFor={spacingId} className="flex items-center gap-2 text-sm">
          {t("lineSpacing")}
          <Select
            id={spacingId}
            value={spacing}
            onChange={(event) => setSpacing(event.target.value)}
          >
            <option value="compact">{t("spacing.compact")}</option>
            <option value="roomy">{t("spacing.roomy")}</option>
            <option value="wide">{t("spacing.wide")}</option>
          </Select>
        </label>
      </div>
      <p className="text-xs text-muted-foreground">{t("timeline")}</p>
      {connection !== "failed" && (
        <div
          ref={region}
          role="region"
          aria-label={t("title")}
          aria-live="off"
          tabIndex={0}
          className={`max-h-[60vh] min-h-64 overflow-y-auto rounded-lg border p-4 focus-visible:outline-2 focus-visible:outline-ring ${textClass} ${spacingClass}`}
          onScroll={() => {
            const element = region.current;
            if (!element) return;
            const atBottom = element.scrollHeight - element.scrollTop - element.clientHeight <= 40;
            follow.current = atBottom;
            setFollowing(atBottom);
          }}
        >
          {transcript.snapshot.segments.length === 0 && !transcript.partial && (
            <p className="text-muted-foreground">{t("empty")}</p>
          )}
          <ol className="flex flex-col gap-4">
            {interlinear(
              transcript.snapshot.segments,
              target ? transcript.translations : [],
              target ? transcript.failed : [],
            ).map((group) => {
              const first = group.lines[0]!;
              const original = group.lines.map((line) => line.text).join(" ");
              return (
                <li key={first.seq} data-seq={first.seq}>
                  <time
                    aria-label={t("recordingTime", { time: recordingTime(first.start_ms) })}
                    className="mb-1 block font-mono text-xs text-muted-foreground"
                  >
                    {recordingTime(first.start_ms)}
                  </time>
                  {group.translation && target ? (
                    <>
                      <p lang={target.code} dir={target.rtl ? "rtl" : "ltr"}>
                        {group.translation.text}
                      </p>
                      {!hideOriginal && (
                        <p
                          lang={sourceLanguage}
                          className="mt-1 text-[0.8em] text-muted-foreground"
                        >
                          {original}
                        </p>
                      )}
                    </>
                  ) : (
                    <>
                      <p lang={sourceLanguage}>{original}</p>
                      {group.failed && (
                        <p className="mt-1 text-sm text-muted-foreground">
                          {t("translationUnavailable")}
                        </p>
                      )}
                    </>
                  )}
                </li>
              );
            })}
          </ol>
          {transcript.partial && (
            <p className="mt-4 text-muted-foreground" aria-label={t("partial")}>
              {transcript.partial.text}
            </p>
          )}
        </div>
      )}
      {!following && connection !== "failed" && (
        <Button
          className="self-center"
          onClick={() => {
            follow.current = true;
            setFollowing(true);
            if (region.current) region.current.scrollTop = region.current.scrollHeight;
          }}
        >
          {t("jump")}
        </Button>
      )}
      <p
        className="sr-only"
        role="status"
        aria-live="polite"
        aria-atomic="true"
        data-testid="live-announcement"
      >
        {announcement}
      </p>
    </div>
  );
}
