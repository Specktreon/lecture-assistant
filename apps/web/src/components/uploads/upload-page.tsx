"use client";

import { useTranslations } from "next-intl";
import Link from "next/link";
import { useId, useState } from "react";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth/session";
import { ApiError, isNotFound, useLecture } from "@/lib/courses";
import { errorKey, type ErrorKey } from "@/lib/errors";
import { decodeToPcm16, MAX_FILE_BYTES, uploadRecording, type UploadProgress } from "@/lib/uploads";

import { NotFoundPanel } from "../courses/shared";

type Phase = "idle" | "decoding" | "uploading" | "done";

export interface UploadDeps {
  decode: (file: Blob) => Promise<Int16Array>;
}

const defaults: UploadDeps = { decode: decodeToPcm16 };

/** Upload a recording made elsewhere (a phone, a recorder): it gets the same final
 * transcript, translations and study materials as a live lecture (ADR 0030). */
export function UploadPage({
  lectureId,
  deps = defaults,
}: {
  lectureId: string;
  deps?: UploadDeps;
}) {
  const t = useTranslations("upload");
  const te = useTranslations("errors");
  const { client } = useAuth();
  const lecture = useLecture(lectureId);
  const inputId = useId();
  const [file, setFile] = useState<File | null>(null);
  const [consent, setConsent] = useState(false);
  const [phase, setPhase] = useState<Phase>("idle");
  const [progress, setProgress] = useState<UploadProgress>({ sent: 0, total: 0 });
  const [error, setError] = useState<ErrorKey | "decode" | "tooLarge" | null>(null);

  if (lecture.isPending) return <p role="status">{t("loading")}</p>;
  if (isNotFound(lecture.error)) return <NotFoundPanel />;
  if (lecture.isError) return <Alert tone="error">{te("generic")}</Alert>;
  const l = lecture.data;
  if (!l.viewer.can_manage) return <NotFoundPanel />;

  async function upload() {
    if (!file) return;
    setError(null);
    if (file.size > MAX_FILE_BYTES) {
      setError("tooLarge");
      return;
    }
    setPhase("decoding");
    let pcm: Int16Array;
    try {
      pcm = await deps.decode(file);
    } catch {
      setPhase("idle");
      setError("decode");
      return;
    }
    setPhase("uploading");
    try {
      await uploadRecording(client, lectureId, pcm, setProgress);
      setPhase("done");
    } catch (caught) {
      setPhase("idle");
      setError(errorKey(caught instanceof ApiError ? caught.problem : caught));
    }
  }

  const busy = phase === "decoding" || phase === "uploading";
  const percent = progress.total ? Math.round((progress.sent / progress.total) * 100) : 0;

  return (
    <div className="flex max-w-2xl flex-col gap-6">
      <header className="flex flex-col gap-2">
        <p className="text-sm">
          <Link href={`/lectures/${l.id}`} className="underline underline-offset-4">
            {l.title}
          </Link>
        </p>
        <h1 className="text-2xl font-semibold">{t("title")}</h1>
        <p className="max-w-prose text-muted-foreground">{t("explain")}</p>
      </header>

      {phase === "done" ? (
        <Alert tone="success">
          <p>{t("done")}</p>
          <Link href={`/lectures/${l.id}/transcript`} className="underline underline-offset-4">
            {t("openTranscript")}
          </Link>
        </Alert>
      ) : (
        <form
          className="flex flex-col gap-4"
          onSubmit={(event) => {
            event.preventDefault();
            void upload();
          }}
        >
          <div className="flex flex-col gap-1.5">
            <label htmlFor={inputId} className="text-sm font-medium">
              {t("file")}
            </label>
            <input
              id={inputId}
              type="file"
              accept="audio/*,video/*,.m4a,.mp3,.wav,.ogg,.webm,.aac,.flac"
              disabled={busy}
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              className="w-full max-w-full min-w-0 text-sm file:mr-3 file:rounded-md file:border file:bg-background file:px-3 file:py-1.5"
            />
            <p className="text-sm text-muted-foreground">{t("fileHint")}</p>
          </div>
          <label className="flex items-start gap-3">
            <input
              type="checkbox"
              checked={consent}
              disabled={busy}
              onChange={(event) => setConsent(event.target.checked)}
              className="mt-1 size-4 accent-primary"
            />
            <span>{t("consent")}</span>
          </label>
          <Button type="submit" className="self-start" disabled={!file || !consent || busy}>
            {error && error !== "decode" && error !== "tooLarge" ? t("resume") : t("start")}
          </Button>
        </form>
      )}

      {phase === "decoding" && <p role="status">{t("decoding")}</p>}
      {phase === "uploading" && (
        <div className="flex flex-col gap-2">
          <p role="status">{t("progress", { sent: progress.sent, total: progress.total })}</p>
          <progress
            className="h-2 w-full accent-primary"
            max={100}
            value={percent}
            aria-label={t("progressLabel")}
          />
        </div>
      )}
      {error && (
        <Alert tone="error">
          {error === "decode" ? t("decodeError") : error === "tooLarge" ? t("tooLarge") : te(error)}
        </Alert>
      )}
    </div>
  );
}
