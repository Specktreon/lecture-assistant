"use client";

import type { CourseOut } from "@lecture-assistant/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { CalendarDays } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import Link from "next/link";
import { useId, useState, type FormEvent } from "react";

import { useSubmit } from "@/components/auth/use-submit";
import { EmptyState } from "@/components/empty-state";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Textarea } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/session";
import { useTrackOnce } from "@/lib/track";
import {
  formatJoinCode,
  groupByWeek,
  isNotFound,
  useCourse,
  useLectures,
  useRoster,
} from "@/lib/courses";

import { absoluteUrl, Chip, CopyButton, LectureChip, NotFoundPanel } from "./shared";

export function CoursePage({ courseId }: { courseId: string }) {
  const t = useTranslations("courses");
  const te = useTranslations("errors");
  const course = useCourse(courseId);
  useTrackOnce("course.opened", { course_id: courseId }, course.isSuccess);

  if (course.isPending) return <p role="status">{t("loading")}</p>;
  if (isNotFound(course.error)) return <NotFoundPanel />;
  if (course.isError) return <Alert tone="error">{te("generic")}</Alert>;

  const c = course.data;
  const manage = c.viewer.can_manage;
  const archived = c.status === "archived";

  return (
    <div className="flex flex-col gap-10">
      <header className="flex flex-col gap-2">
        <p className="text-sm">
          <Link href="/courses" className="underline underline-offset-4">
            {t("back")}
          </Link>
        </p>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-semibold">{c.title}</h1>
          {c.code && <span className="text-muted-foreground">{c.code}</span>}
          {archived && <Chip kind="courseArchived">{t("archived")}</Chip>}
        </div>
        {c.teachers.length > 0 && (
          <p className="text-sm text-muted-foreground">
            {t("taughtBy", { names: c.teachers.map((teacher) => teacher.full_name).join(", ") })}
          </p>
        )}
        {c.description && <p className="max-w-prose whitespace-pre-line">{c.description}</p>}
        {manage && (
          <p className="text-sm">
            <Link href={`/courses/${c.id}/analytics`} className="underline underline-offset-4">
              {t("analytics")}
            </Link>
          </p>
        )}
        {archived && <Alert>{t("archivedNotice")}</Alert>}
      </header>
      <LecturesSection course={c} />
      {manage && !archived && <JoinCodePanel course={c} />}
      {manage && <RosterSection course={c} />}
      {manage && !archived && <CourseSettings course={c} />}
    </div>
  );
}

function LecturesSection({ course }: { course: CourseOut }) {
  const t = useTranslations("lectures");
  const te = useTranslations("errors");
  const format = useFormatter();
  const manage = course.viewer.can_manage;
  const [showArchived, setShowArchived] = useState(false);
  const lectures = useLectures(course.id, manage && showArchived);
  const toggleId = useId();

  return (
    <section aria-labelledby="lectures-heading" className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="lectures-heading" className="text-lg font-semibold">
          {t("title")}
        </h2>
        <div className="flex flex-wrap items-center gap-4">
          {manage && (
            <label htmlFor={toggleId} className="flex items-center gap-2 text-sm">
              <input
                id={toggleId}
                type="checkbox"
                checked={showArchived}
                onChange={(event) => setShowArchived(event.target.checked)}
                className="size-4 accent-primary"
              />
              {t("showArchived")}
            </label>
          )}
          {manage && course.status === "active" && (
            <Button asChild>
              <Link href={`/courses/${course.id}/lectures/new`}>{t("new")}</Link>
            </Button>
          )}
        </div>
      </div>
      {lectures.isPending && <p role="status">{t("loading")}</p>}
      {lectures.isError && <Alert tone="error">{te("generic")}</Alert>}
      {lectures.data?.items.length === 0 && (
        <EmptyState
          icon={CalendarDays}
          title={t("emptyTitle")}
          body={manage ? t("emptyStaff") : t("emptyStudent")}
        />
      )}
      {lectures.data &&
        groupByWeek(lectures.data.items).map((week) => {
          const headingId = `week-${week.start.getTime()}`;
          return (
            <section key={headingId} aria-labelledby={headingId} className="flex flex-col gap-2">
              <h3 id={headingId} className="text-sm font-semibold text-muted-foreground">
                {t("week", {
                  date: format.dateTime(week.start, { dateStyle: "long" }),
                })}
              </h3>
              <ul className="flex flex-col gap-2">
                {week.lectures.map((lecture) => (
                  <li key={lecture.id}>
                    <Link
                      href={`/lectures/${lecture.id}`}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border p-3 hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
                    >
                      <span className="flex flex-col">
                        <span className="font-medium">{lecture.title}</span>
                        <span className="text-sm text-muted-foreground">
                          {format.dateTime(new Date(lecture.scheduled_start), {
                            weekday: "long",
                            day: "numeric",
                            month: "long",
                            hour: "2-digit",
                            minute: "2-digit",
                          })}
                        </span>
                      </span>
                      <LectureChip lecture={lecture} />
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          );
        })}
    </section>
  );
}

function useCourseMutation(courseId: string) {
  const queryClient = useQueryClient();
  const submit = useSubmit();
  async function mutate(action: () => Promise<{ error?: unknown; response: Response }>) {
    const ok = await submit.run(async () => {
      const { error, response } = await action();
      return response.ok ? undefined : (error ?? {});
    });
    if (ok) await queryClient.invalidateQueries({ queryKey: ["courses", courseId] });
    return ok;
  }
  return { ...submit, mutate };
}

function JoinCodePanel({ course }: { course: CourseOut }) {
  const t = useTranslations("courses.code");
  const te = useTranslations("errors");
  const { client } = useAuth();
  const { pending, error, mutate } = useCourseMutation(course.id);
  const code = course.join_code ?? "";
  const path = { course_id: course.id };
  const toggleId = useId();

  return (
    <section aria-labelledby="code-heading" className="flex flex-col gap-3">
      <h2 id="code-heading" className="text-lg font-semibold">
        {t("title")}
      </h2>
      <p className="max-w-prose text-sm text-muted-foreground">{t("explain")}</p>
      <div className="flex flex-wrap items-center gap-4">
        <span
          className="rounded-md border px-3 py-1 font-mono text-2xl tracking-widest"
          aria-label={t("current", { code: code.split("").join(" ") })}
        >
          {formatJoinCode(code)}
        </span>
        <CopyButton text={code} label={t("copyCode")} />
        <CopyButton text={absoluteUrl(`/join/${code}`)} label={t("copyLink")} />
      </div>
      <div className="flex flex-wrap items-center gap-4">
        <label htmlFor={toggleId} className="flex items-center gap-2 text-sm">
          <input
            id={toggleId}
            type="checkbox"
            checked={course.join_enabled ?? false}
            disabled={pending}
            onChange={(event) =>
              void mutate(() =>
                client.PATCH("/api/v1/courses/{course_id}", {
                  params: { path },
                  body: { join_enabled: event.target.checked },
                }),
              )
            }
            className="size-4 accent-primary"
          />
          {t("enabled")}
        </label>
        <Button
          variant="outline"
          disabled={pending}
          onClick={() =>
            void mutate(() =>
              client.POST("/api/v1/courses/{course_id}/join-code/rotate", { params: { path } }),
            )
          }
        >
          {t("rotate")}
        </Button>
      </div>
      <p className="max-w-prose text-sm text-muted-foreground">{t("rotateHint")}</p>
      {error && <Alert tone="error">{te(error)}</Alert>}
    </section>
  );
}

function RosterSection({ course }: { course: CourseOut }) {
  const t = useTranslations("courses.roster");
  const te = useTranslations("errors");
  const format = useFormatter();
  const { client } = useAuth();
  const roster = useRoster(course.id, true);
  const { error, mutate } = useCourseMutation(course.id);
  const archived = course.status === "archived";

  return (
    <section aria-labelledby="roster-heading" className="flex flex-col gap-3">
      <h2 id="roster-heading" className="text-lg font-semibold">
        {t("title", { count: course.student_count ?? 0 })}
      </h2>
      {error && <Alert tone="error">{te(error)}</Alert>}
      {roster.isPending && <p role="status">{t("loading")}</p>}
      {roster.isError && <Alert tone="error">{te("generic")}</Alert>}
      {roster.data?.items.length === 0 && <p>{t("empty")}</p>}
      {roster.data && roster.data.items.length > 0 && (
        <div className="overflow-x-auto rounded-lg border">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">{t("caption")}</caption>
            <thead className="bg-muted">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">
                  {t("student")}
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  {t("joined")}
                </th>
                {!archived && (
                  <th scope="col" className="px-3 py-2 font-medium">
                    <span className="sr-only">{t("actions")}</span>
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {roster.data.items.map((student) => {
                const name = student.full_name || student.email;
                return (
                  <tr key={student.id} className="border-t">
                    <td className="px-3 py-2">
                      <div className="font-medium">{student.full_name || "—"}</div>
                      <div className="text-muted-foreground">{student.email}</div>
                    </td>
                    <td className="px-3 py-2">
                      {format.dateTime(new Date(student.enrolled_at), { dateStyle: "medium" })}
                    </td>
                    {!archived && (
                      <td className="px-3 py-2 text-right">
                        <Button
                          variant="outline"
                          className="h-8"
                          aria-label={t("removeNamed", { name })}
                          onClick={() =>
                            void mutate(() =>
                              client.DELETE("/api/v1/courses/{course_id}/students/{user_id}", {
                                params: { path: { course_id: course.id, user_id: student.id } },
                              }),
                            )
                          }
                        >
                          {t("remove")}
                        </Button>
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {!archived && <p className="max-w-prose text-sm text-muted-foreground">{t("removeHint")}</p>}
    </section>
  );
}

function CourseSettings({ course }: { course: CourseOut }) {
  const t = useTranslations("courses.settings");
  const te = useTranslations("errors");
  const { client } = useAuth();
  const { pending, error, mutate } = useCourseMutation(course.id);
  const [saved, setSaved] = useState(false);
  const descriptionId = useId();

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setSaved(false);
    const ok = await mutate(() =>
      client.PATCH("/api/v1/courses/{course_id}", {
        params: { path: { course_id: course.id } },
        body: {
          title: String(form.get("title") ?? ""),
          code: String(form.get("code") ?? ""),
          description: String(form.get("description") ?? ""),
        },
      }),
    );
    setSaved(ok);
  }

  return (
    <section aria-labelledby="settings-heading" className="flex max-w-xl flex-col gap-3">
      <h2 id="settings-heading" className="text-lg font-semibold">
        {t("title")}
      </h2>
      <form onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
        <Field
          label={t("name")}
          name="title"
          defaultValue={course.title}
          maxLength={200}
          required
        />
        <Field label={t("code")} name="code" defaultValue={course.code} maxLength={40} />
        <div className="flex flex-col gap-1.5">
          <label htmlFor={descriptionId} className="text-sm font-medium">
            {t("description")}
          </label>
          <Textarea
            id={descriptionId}
            name="description"
            defaultValue={course.description}
            maxLength={4000}
          />
        </div>
        <div>
          <Button type="submit" disabled={pending}>
            {t("save")}
          </Button>
        </div>
      </form>
      {error && <Alert tone="error">{te(error)}</Alert>}
      {saved && <Alert tone="success">{t("saved")}</Alert>}
    </section>
  );
}
