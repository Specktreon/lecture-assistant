"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import Link from "next/link";
import { useEffect } from "react";
import { useRouter } from "next/navigation";

import { useSubmit } from "@/components/auth/use-submit";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth/session";
import { isNotFound, useLecture, useLectureByToken } from "@/lib/courses";
import { useTrackOnce } from "@/lib/track";

import { SlidesSection } from "./slides-section";
import { absoluteUrl, CopyButton, LectureChip, NotFoundPanel, useLanguages } from "./shared";

export function LecturePage({ lectureId }: { lectureId: string }) {
  const t = useTranslations("lectures");
  const te = useTranslations("errors");
  const format = useFormatter();
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const lecture = useLecture(lectureId);
  useTrackOnce(
    "lecture.opened",
    { lecture_id: lectureId, course_id: lecture.data?.course_id },
    lecture.isSuccess,
  );
  const languages = useLanguages();
  const { pending, error, run } = useSubmit();

  if (lecture.isPending) return <p role="status">{t("loading")}</p>;
  if (isNotFound(lecture.error)) return <NotFoundPanel />;
  if (lecture.isError) return <Alert tone="error">{te("generic")}</Alert>;

  const l = lecture.data;
  const manage = l.viewer.can_manage;
  const archived = l.status === "archived";
  const language = languages.data?.find((lang) => lang.code === l.source_language);
  const path = { lecture_id: l.id };

  async function setArchived(value: boolean) {
    const ok = await run(async () => {
      const { error: failure, response } = value
        ? await client.DELETE("/api/v1/lectures/{lecture_id}", { params: { path } })
        : await client.PATCH("/api/v1/lectures/{lecture_id}", {
            params: { path },
            body: { status: "scheduled" },
          });
      return response.ok ? undefined : (failure ?? {});
    });
    if (ok) {
      await queryClient.invalidateQueries({ queryKey: ["lectures", l.id] });
      await queryClient.invalidateQueries({ queryKey: ["courses", l.course_id] });
    }
  }

  return (
    <div className="flex max-w-3xl flex-col gap-8">
      <header className="flex flex-col gap-2">
        <p className="text-sm">
          <Link href={`/courses/${l.course_id}`} className="underline underline-offset-4">
            {l.course_title}
          </Link>
        </p>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-semibold">{l.title}</h1>
          <LectureChip lecture={l} />
        </div>
      </header>
      <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-[max-content_1fr]">
        <dt className="font-medium">{t("when")}</dt>
        <dd>
          {format.dateTime(new Date(l.scheduled_start), { dateStyle: "full", timeStyle: "short" })}
          {l.scheduled_end &&
            ` – ${format.dateTime(new Date(l.scheduled_end), { timeStyle: "short" })}`}
        </dd>
        <dt className="font-medium">{t("language")}</dt>
        <dd>{language?.native_name ?? l.source_language}</dd>
      </dl>
      {l.description && <p className="whitespace-pre-line">{l.description}</p>}
      {!archived && (
        <div className="flex flex-wrap gap-3">
          <Button asChild>
            <Link href={`/lectures/${l.id}/live`}>{t("watchLive")}</Link>
          </Button>
          <Button asChild variant="outline">
            <Link href={`/lectures/${l.id}/transcript`}>{t("transcript")}</Link>
          </Button>
          <Button asChild variant="outline">
            <Link href={`/lectures/${l.id}/materials`}>{t("materials")}</Link>
          </Button>
        </div>
      )}
      {!archived && <SlidesSection lectureId={l.id} manage={manage} />}
      {manage && (
        <section aria-labelledby="manage-heading" className="flex flex-col gap-4">
          <h2 id="manage-heading" className="text-lg font-semibold">
            {t("manage")}
          </h2>
          {l.invite_token && !archived && (
            <div className="flex flex-col gap-2">
              <p className="max-w-prose text-sm text-muted-foreground">{t("linkExplain")}</p>
              <div className="flex flex-wrap items-center gap-3">
                <code className="rounded-md border px-2 py-1 text-sm break-all">
                  {absoluteUrl(`/l/${l.invite_token}`)}
                </code>
                <CopyButton text={absoluteUrl(`/l/${l.invite_token}`)} label={t("copyLink")} />
              </div>
            </div>
          )}
          <div className="flex flex-wrap gap-3">
            {!archived && (
              <Button asChild>
                <Link href={`/lectures/${l.id}/record`}>{t("record")}</Link>
              </Button>
            )}
            {!archived && (
              <Button asChild variant="outline">
                <Link href={`/lectures/${l.id}/upload`}>{t("uploadRecording")}</Link>
              </Button>
            )}
            {!archived && (
              <Button asChild variant="outline">
                <Link href={`/lectures/${l.id}/edit`}>{t("edit")}</Link>
              </Button>
            )}
            <Button
              variant="outline"
              disabled={pending}
              onClick={() => void setArchived(!archived)}
            >
              {archived ? t("restore") : t("archive")}
            </Button>
          </div>
          {error && <Alert tone="error">{te(error)}</Alert>}
        </section>
      )}
    </div>
  );
}

/** /l/[token]: open a lecture from its link. Never enrolls anyone (blueprint L3). */
export function LectureLink({ token }: { token: string }) {
  const t = useTranslations("lectures");
  const te = useTranslations("errors");
  const router = useRouter();
  const lecture = useLectureByToken(token);
  const id = lecture.data?.id;

  useEffect(() => {
    if (id) router.replace(`/lectures/${id}`);
  }, [id, router]);

  if (isNotFound(lecture.error)) return <NotFoundPanel />;
  if (lecture.isError) return <Alert tone="error">{te("generic")}</Alert>;
  return <p role="status">{t("opening")}</p>;
}
