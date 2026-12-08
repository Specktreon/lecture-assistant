"use client";

import type {
  LiveState,
  RecordingSessionOut,
  RecorderTicket,
  SegmentOut,
} from "@lecture-assistant/api-client";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { NotFoundPanel } from "@/components/courses/shared";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth/session";
import { ApiError, isNotFound, useLecture } from "@/lib/courses";
import { errorKey, type ErrorKey } from "@/lib/errors";
import {
  type ConnectionState,
  type RecorderConnection,
  type ServerMessage,
} from "@/lib/recorder/connection";
import { captureDeficit, FrameAssembler, frameLevel, FRAME_MS } from "@/lib/recorder/pcm";

import { browserRecorder, type Microphone, type RecorderRuntime } from "./runtime";

export function RecorderPage({
  lectureId,
  runtime = browserRecorder,
}: {
  lectureId: string;
  runtime?: RecorderRuntime;
}) {
  const t = useTranslations("recorder");
  const te = useTranslations("errors");
  const { client } = useAuth();
  const lecture = useLecture(lectureId);
  const allowed = lecture.data?.viewer.can_manage && lecture.data.status !== "archived";
  const live = useQuery({
    queryKey: ["lectures", lectureId, "recording"],
    enabled: Boolean(allowed),
    queryFn: async () => {
      const { data, error, response } = await client.GET(
        "/api/v1/lectures/{lecture_id}/live/state",
        {
          params: { path: { lecture_id: lectureId } },
        },
      );
      if (!data) throw new ApiError(response.status, error);
      return data;
    },
  });

  if (!lecture.data && isNotFound(lecture.error)) return <NotFoundPanel />;
  if ((!lecture.data && lecture.isError) || (!live.data && live.isError))
    return <Alert tone="error">{te("generic")}</Alert>;
  if (lecture.isPending) return <p role="status">{t("loading")}</p>;
  if (!allowed) return <NotFoundPanel showJoin={false} />;
  if (!live.data) return <p role="status">{t("loading")}</p>;

  return (
    <RecorderControls
      lectureId={lectureId}
      title={lecture.data.title}
      initial={live.data}
      runtime={runtime}
    />
  );
}

type WarningKey =
  | "background"
  | "muted"
  | "microphoneEnded"
  | "captureGap"
  | "wakeUnavailable"
  | "bufferFailed"
  | "asrUnavailable";

function timer(ms: number): string {
  const seconds = Math.floor(ms / 1000);
  return `${Math.floor(seconds / 3600)
    .toString()
    .padStart(2, "0")}:${Math.floor((seconds % 3600) / 60)
    .toString()
    .padStart(2, "0")}:${(seconds % 60).toString().padStart(2, "0")}`;
}

function pageHidden() {
  return document.visibilityState === "hidden";
}

function RecorderControls({
  lectureId,
  title,
  initial,
  runtime,
}: {
  lectureId: string;
  title: string;
  initial: LiveState;
  runtime: RecorderRuntime;
}) {
  const t = useTranslations("recorder");
  const te = useTranslations("errors");
  const { client } = useAuth();
  const open = initial.session?.status !== "ended" ? initial.session : null;
  const [recording, setRecording] = useState<RecordingSessionOut | null>(open);
  const [consent, setConsent] = useState(false);
  const [pending, setPending] = useState(false);
  const [state, setState] = useState<ConnectionState | "idle">("idle");
  const [error, setError] = useState<ErrorKey | "microphone">("generic");
  const [hasError, setHasError] = useState(false);
  const [warning, setWarning] = useState<WarningKey | null>(null);
  const [level, setLevel] = useState(0);
  const [duration, setDuration] = useState(open ? (open.last_seq + 1) * FRAME_MS : 0);
  const [segments, setSegments] = useState<SegmentOut[]>(initial.segments);
  const [partial, setPartial] = useState("");
  const [safe, setSafe] = useState(false);
  const [forced, setForced] = useState(false);
  const [locallyPaused, setLocallyPaused] = useState(open?.status === "paused");
  const connection = useRef<RecorderConnection | null>(null);
  const microphone = useRef<Microphone | null>(null);
  const assembler = useRef<FrameAssembler | null>(null);
  const session = useRef(recording);
  const nextSeq = useRef(0);
  const capturing = useRef(false);
  const pauseRequested = useRef(open?.status === "paused");
  const mounted = useRef(true);
  const wake = useRef<{ release(): Promise<void> } | null>(null);
  const wakeRequested = useRef(false);
  const captureClock = useRef({ at: 0, frames: 0 });

  function updateSession(value: RecordingSessionOut) {
    session.current = value;
    setRecording(value);
  }

  async function releaseWake() {
    const lock = wake.current;
    wake.current = null;
    await lock?.release().catch(() => undefined);
  }

  async function acquireWake() {
    if (wake.current || wakeRequested.current || pageHidden()) return;
    wakeRequested.current = true;
    try {
      const lock = await runtime.wake();
      if (!mounted.current || !microphone.current || pageHidden()) {
        await lock?.release().catch(() => undefined);
        return;
      }
      wake.current = lock;
      if (!lock) setWarning("wakeUnavailable");
    } catch {
      if (mounted.current) setWarning("wakeUnavailable");
    } finally {
      wakeRequested.current = false;
    }
  }

  function append(frames: Uint8Array[]) {
    for (const frame of frames) {
      const seq = nextSeq.current++;
      captureClock.current.frames += 1;
      setLevel(frameLevel(frame));
      setDuration(nextSeq.current * FRAME_MS);
      void connection.current?.push(seq, frame).catch(() => {
        capturing.current = false;
        if (mounted.current) setWarning("bufferFailed");
      });
    }
  }

  function checkCaptureGap() {
    if (!capturing.current) return;
    const clock = captureClock.current;
    const missing = captureDeficit(performance.now() - clock.at, clock.frames);
    if (missing > 0) {
      const from = nextSeq.current * FRAME_MS;
      connection.current?.captureGap(from, from + missing);
      captureClock.current = { at: performance.now(), frames: 0 };
      setWarning("captureGap");
    }
  }

  function enableCapture(enabled: boolean) {
    if (enabled && !capturing.current) captureClock.current = { at: performance.now(), frames: 0 };
    capturing.current = enabled;
    if (!enabled) setLevel(0);
  }

  async function closeMicrophone() {
    const mic = microphone.current;
    microphone.current = null;
    await mic?.stop().catch(() => undefined);
    await releaseWake();
  }

  async function openMicrophone() {
    if (microphone.current) return;
    const mic = await runtime.microphone(
      (samples) => {
        if (!capturing.current || !assembler.current) return;
        checkCaptureGap();
        append(assembler.current.push(samples));
      },
      (event) => {
        if (!mounted.current) return;
        if (event === "muted") setWarning("muted");
        if (event === "unmuted") {
          checkCaptureGap();
          setWarning((value) => (value === "muted" ? null : value));
        }
        if (event === "ended") {
          pauseRequested.current = true;
          setLocallyPaused(true);
          enableCapture(false);
          setWarning("microphoneEnded");
          const current = session.current;
          if (current && current.status !== "ended") {
            setPending(true);
            // Resume stays disabled until automatic pause and media cleanup finish.
            void closeMicrophone()
              .then(() =>
                client.POST("/api/v1/recording-sessions/{session_id}/pause", {
                  params: { path: { session_id: current.id } },
                }),
              )
              .then(({ data, error: failure, response }) => {
                if (!data) throw new ApiError(response.status, failure);
                if (mounted.current) updateSession(data);
              })
              .catch((failure) => {
                if (mounted.current) {
                  setHasError(true);
                  setError(failure instanceof ApiError ? errorKey(failure.problem) : "network");
                }
              })
              .finally(() => {
                if (mounted.current) setPending(false);
              });
          } else void closeMicrophone();
        }
      },
    );
    if (!mounted.current) {
      await mic.stop();
      return;
    }
    microphone.current = mic;
    assembler.current = new FrameAssembler(mic.sampleRate);
  }

  async function catchUp() {
    let after = -1;
    for (;;) {
      const { data } = await client.GET("/api/v1/lectures/{lecture_id}/live/state", {
        params: { path: { lecture_id: lectureId }, query: { after_seq: after } },
      });
      if (!data || !mounted.current) return;
      setSegments((previous) => {
        const bySeq = new Map(previous.map((segment) => [segment.seq, segment]));
        data.segments.forEach((segment) => bySeq.set(segment.seq, segment));
        return [...bySeq.values()].sort((a, b) => a.seq - b.seq);
      });
      if (data.segments.length < 500) return;
      const last = data.segments[data.segments.length - 1];
      if (!last || last.seq <= after) return;
      after = last.seq;
    }
  }

  function message(value: ServerMessage) {
    if (!mounted.current) return;
    if (value.type === "hello_ack" || value.type === "status") {
      if (value.type === "hello_ack") {
        nextSeq.current = Math.max(nextSeq.current, value.next_seq);
        void catchUp().catch(() => undefined);
      }
      const current = session.current;
      if (current) updateSession({ ...current, status: value.status });
      enableCapture(
        value.status === "live" && !pauseRequested.current && Boolean(microphone.current),
      );
      if (value.status === "paused") {
        pauseRequested.current = true;
        setLocallyPaused(true);
        void closeMicrophone();
      }
      if (value.status === "ended") {
        void closeMicrophone();
        setState("stopped");
      }
    }
    if (value.type === "partial") setPartial(value.text);
    if (value.type === "final") {
      setPartial("");
      setSegments((previous) =>
        [
          ...previous.filter((line) => line.seq !== value.seq),
          {
            seq: value.seq,
            text: value.text,
            start_ms: value.start_ms,
            end_ms: value.end_ms,
            recording_session_id: session.current?.id ?? null,
          },
        ].sort((a, b) => a.seq - b.seq),
      );
    }
    if (value.type === "warning") setWarning("asrUnavailable");
    if (value.type === "stopped") {
      enableCapture(false);
      setDuration(value.duration_ms);
      setSafe(true);
      setPartial("");
      const current = session.current;
      if (current)
        updateSession({
          ...current,
          status: "ended",
          duration_ms: value.duration_ms,
          gaps: value.gaps,
        });
      void closeMicrophone();
    }
  }

  async function begin() {
    setPending(true);
    setHasError(false);
    try {
      await openMicrophone();
      if (!mounted.current) return;
      let first: RecorderTicket;
      if (session.current) {
        const result = await client.POST("/api/v1/recording-sessions/{session_id}/ticket", {
          params: { path: { session_id: session.current.id } },
        });
        if (!result.data) throw new ApiError(result.response.status, result.error);
        first = result.data;
      } else {
        const result = await client.POST("/api/v1/lectures/{lecture_id}/recording-sessions", {
          params: { path: { lecture_id: lectureId } },
          body: { consent_confirmed: true },
        });
        if (!result.data) throw new ApiError(result.response.status, result.error);
        first = result.data;
      }
      if (!mounted.current) return;
      updateSession(first.session);
      const store = runtime.store(first.session.id);
      nextSeq.current = Math.max(first.session.last_seq, await store.maxSeq()) + 1;
      if (!mounted.current) return;
      let initialTicket: RecorderTicket | null = first;
      connection.current = runtime.connection({
        sessionId: first.session.id,
        store,
        async ticket() {
          if (initialTicket) {
            const value = initialTicket;
            initialTicket = null;
            return { ticket: value.ticket, ingestUrl: value.ingest_url };
          }
          const result = await client.POST("/api/v1/recording-sessions/{session_id}/ticket", {
            params: { path: { session_id: first.session.id } },
          });
          if (!result.data) throw new ApiError(result.response.status, result.error);
          return { ticket: result.data.ticket, ingestUrl: result.data.ingest_url };
        },
        shouldRetryTicket: (failure) =>
          !(failure instanceof ApiError && [401, 403, 404, 409].includes(failure.status)),
        onState(value) {
          if (!mounted.current) return;
          setState(value);
          if (value === "failed") {
            enableCapture(false);
            void closeMicrophone();
          }
        },
        onMessage: message,
      });
      setState("connecting");
      await connection.current.connect();
      await acquireWake();
    } catch (failure) {
      await closeMicrophone();
      setHasError(true);
      setError(failure instanceof ApiError ? errorKey(failure.problem) : "microphone");
    } finally {
      if (mounted.current) setPending(false);
    }
  }

  async function togglePause() {
    const current = session.current;
    if (!current) return;
    setPending(true);
    setHasError(false);
    const resume = pauseRequested.current || current.status === "paused" || !microphone.current;
    // A privacy pause takes effect locally before any network request can complete.
    pauseRequested.current = true;
    setLocallyPaused(true);
    enableCapture(false);
    try {
      if (resume) await openMicrophone();
      else {
        assembler.current = null;
        await closeMicrophone();
      }
      const result = resume
        ? await client.POST("/api/v1/recording-sessions/{session_id}/resume", {
            params: { path: { session_id: current.id } },
          })
        : await client.POST("/api/v1/recording-sessions/{session_id}/pause", {
            params: { path: { session_id: current.id } },
          });
      if (!result.data) throw new ApiError(result.response.status, result.error);
      updateSession(result.data);
      // Discard the incomplete pre-pause block so private discussion is never included.
      if (microphone.current) assembler.current = new FrameAssembler(microphone.current.sampleRate);
      pauseRequested.current = result.data.status !== "live";
      setLocallyPaused(pauseRequested.current);
      enableCapture(result.data.status === "live");
      if (result.data.status === "live") {
        setWarning((value) => (value === "microphoneEnded" || value === "muted" ? null : value));
        await acquireWake();
      } else {
        await closeMicrophone();
      }
    } catch (failure) {
      enableCapture(false);
      await closeMicrophone();
      setHasError(true);
      setError(failure instanceof ApiError ? errorKey(failure.problem) : "microphone");
    } finally {
      setPending(false);
    }
  }

  async function stop(force = false) {
    const current = session.current;
    if (!current) return;
    setHasError(false);
    checkCaptureGap();
    enableCapture(false);
    append(assembler.current?.flush() ?? []);
    await closeMicrophone();
    setState("stopping");
    try {
      if (force) {
        const {
          data,
          error: failure,
          response,
        } = await client.POST("/api/v1/recording-sessions/{session_id}/stop", {
          params: { path: { session_id: current.id } },
        });
        if (!data) throw new ApiError(response.status, failure);
        updateSession(data);
        connection.current?.dispose();
        setState("stopped");
        setForced(true);
      } else {
        await connection.current?.stop(nextSeq.current - 1);
      }
    } catch (failure) {
      if (force) {
        setHasError(true);
        setError(failure instanceof ApiError ? errorKey(failure.problem) : "network");
      }
      // Buffered audio remains in IndexedDB; the fallback remains available.
    }
  }

  useEffect(() => {
    mounted.current = true;
    const visibility = () => {
      if (!connection.current || session.current?.status === "ended") return;
      if (document.visibilityState === "hidden") {
        setWarning("background");
        void releaseWake();
      } else {
        checkCaptureGap();
        void acquireWake();
      }
    };
    const leaving = (event: BeforeUnloadEvent) => {
      if (connection.current && session.current?.status !== "ended") event.preventDefault();
    };
    const interval = setInterval(checkCaptureGap, 1000);
    document.addEventListener("visibilitychange", visibility);
    window.addEventListener("beforeunload", leaving);
    return () => {
      mounted.current = false;
      capturing.current = false;
      clearInterval(interval);
      document.removeEventListener("visibilitychange", visibility);
      window.removeEventListener("beforeunload", leaving);
      void closeMicrophone();
      connection.current?.dispose();
    };
    // Resources intentionally use refs: cleanup must not run when transcript/state changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const connected = state !== "idle";
  const ended = recording?.status === "ended" || state === "stopped";
  return (
    <div className="flex max-w-3xl flex-col gap-6">
      <header className="flex flex-col gap-2">
        <Link href={`/lectures/${lectureId}`} className="text-sm underline underline-offset-4">
          {t("back")}
        </Link>
        <h1 className="text-2xl font-semibold">{t("title")}</h1>
        <p className="text-lg">{title}</p>
      </header>
      <Alert>{t("foreground")}</Alert>
      {recording?.asr_provider === "replay" && <Alert>{t("demo")}</Alert>}
      {hasError && (
        <Alert tone="error">{error === "microphone" ? t("microphoneError") : te(error)}</Alert>
      )}
      {warning && <Alert>{t(`warnings.${warning}`)}</Alert>}
      {safe && <Alert tone="success">{t("safe")}</Alert>}
      {forced && <Alert>{t("forced")}</Alert>}
      {!connected && !ended && (
        <div className="flex flex-col gap-4">
          {recording && <p>{t("recover")}</p>}
          <label className="flex items-start gap-3">
            <input
              type="checkbox"
              checked={consent}
              onChange={(event) => setConsent(event.target.checked)}
              className="mt-1 size-4 accent-primary"
            />
            <span>{t("consent")}</span>
          </label>
          <Button
            className="self-start"
            disabled={!consent || pending}
            onClick={() => void begin()}
          >
            {recording ? t("continue") : t("start")}
          </Button>
        </div>
      )}
      {connected && (
        <section aria-label={t("controls")} className="flex flex-col gap-4 rounded-lg border p-4">
          <output aria-label={t("timer")} className="font-mono text-4xl tabular-nums">
            {timer(duration)}
          </output>
          <p role="status">
            {t(`connection.${state}`)}
            {locallyPaused || recording?.status === "paused" ? ` · ${t("paused")}` : ""}
          </p>
          <label className="flex flex-col gap-2">
            {t("level")}
            <meter min={0} max={1} value={level} className="h-4 w-full" />
          </label>
          {!ended && (
            <div className="flex flex-wrap gap-3">
              {state !== "stopping" && state !== "failed" && (
                <Button
                  variant="outline"
                  disabled={pending || state === "connecting"}
                  onClick={() => void togglePause()}
                >
                  {locallyPaused || recording?.status === "paused" || !microphone.current
                    ? t("resume")
                    : t("pause")}
                </Button>
              )}
              {state !== "stopping" && (
                <Button disabled={pending} onClick={() => void stop()}>
                  {t("stop")}
                </Button>
              )}
              {(state === "stopping" || state === "failed") && (
                <Button variant="outline" onClick={() => void stop(true)}>
                  {t("forceStop")}
                </Button>
              )}
            </div>
          )}
          {state === "stopping" && <p className="text-sm text-muted-foreground">{t("draining")}</p>}
        </section>
      )}
      <section aria-labelledby="recorder-transcript" className="flex flex-col gap-3">
        <h2 id="recorder-transcript" className="text-lg font-semibold">
          {t("transcript")}
        </h2>
        <p className="text-sm text-muted-foreground">{t("unreviewed")}</p>
        {segments.length === 0 && !partial && <p>{t("emptyTranscript")}</p>}
        <ol className="flex flex-col gap-3">
          {segments.map((line) => (
            <li key={line.seq}>
              <time className="mr-3 font-mono text-xs text-muted-foreground">
                {timer(line.start_ms)}
              </time>
              {line.text}
            </li>
          ))}
        </ol>
        {partial && (
          <p className="text-muted-foreground" aria-label={t("partial")}>
            {partial}
          </p>
        )}
      </section>
    </div>
  );
}
