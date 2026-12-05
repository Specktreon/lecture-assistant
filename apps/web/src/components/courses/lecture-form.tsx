"use client";

import type { LectureOut } from "@lecture-assistant/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useId, useState, type FormEvent } from "react";

import { useSubmit } from "@/components/auth/use-submit";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Select, Textarea } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/session";
import { fromLocalInput, isNotFound, toLocalInput, useCourse, useLecture } from "@/lib/courses";

import { NotFoundPanel, useLanguages } from "./shared";

type FieldError = "titleRequired" | "startRequired" | "endBeforeStart" | null;

interface Values {
  title: string;
  description: string;
  scheduled_start: string;
  scheduled_end: string | null;
  source_language: string;
}

function readForm(form: FormData): { values: Values; problem: FieldError; field?: string } {
  const values: Values = {
    title: String(form.get("title") ?? "").trim(),
    description: String(form.get("description") ?? "").trim(),
    scheduled_start: fromLocalInput(String(form.get("start") ?? "")) ?? "",
    scheduled_end: fromLocalInput(String(form.get("end") ?? "")),
    source_language: String(form.get("language") ?? "fr"),
  };
  if (!values.title) return { values, problem: "titleRequired", field: "title" };
  if (!values.scheduled_start) return { values, problem: "startRequired", field: "start" };
  if (
    values.scheduled_end &&
    Date.parse(values.scheduled_end) <= Date.parse(values.scheduled_start)
  )
    return { values, problem: "endBeforeStart", field: "end" };
  return { values, problem: null };
}

/** Create (no `lecture`) or edit a lecture (blueprint L1). */
function LectureForm({
  courseId,
  courseTitle,
  lecture,
}: {
  courseId: string;
  courseTitle: string;
  lecture?: LectureOut;
}) {
  const t = useTranslations("lectures.form");
  const te = useTranslations("errors");
  const { client } = useAuth();
  const router = useRouter();
  const queryClient = useQueryClient();
  const languages = useLanguages();
  const { pending, error, run } = useSubmit();
  const [fieldError, setFieldError] = useState<{ field?: string; key: FieldError }>({ key: null });
  const descriptionId = useId();
  const languageId = useId();

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const { values, problem, field } = readForm(new FormData(event.currentTarget));
    setFieldError({ field, key: problem });
    if (problem) return;
    let saved: LectureOut | undefined;
    await run(async () => {
      const result = lecture
        ? await client.PATCH("/api/v1/lectures/{lecture_id}", {
            params: { path: { lecture_id: lecture.id } },
            body: values,
          })
        : await client.POST("/api/v1/courses/{course_id}/lectures", {
            params: { path: { course_id: courseId } },
            body: values,
          });
      saved = result.data;
      return result.data ? undefined : (result.error ?? {});
    });
    if (saved) {
      await queryClient.invalidateQueries({ queryKey: ["courses", courseId] });
      await queryClient.invalidateQueries({ queryKey: ["lectures", saved.id] });
      router.push(`/lectures/${saved.id}`);
    }
  }

  const errorFor = (name: string) =>
    fieldError.field === name && fieldError.key ? t(fieldError.key) : null;
  const cancelHref = lecture ? `/lectures/${lecture.id}` : `/courses/${courseId}`;

  return (
    <div className="flex max-w-xl flex-col gap-6">
      <div>
        <p className="text-sm text-muted-foreground">{courseTitle}</p>
        <h1 className="text-2xl font-semibold">{lecture ? t("editTitle") : t("newTitle")}</h1>
      </div>
      <form onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
        <Field
          label={t("name")}
          name="title"
          defaultValue={lecture?.title}
          maxLength={200}
          required
          error={errorFor("title")}
        />
        <Field
          label={t("start")}
          name="start"
          type="datetime-local"
          defaultValue={lecture ? toLocalInput(lecture.scheduled_start) : undefined}
          required
          error={errorFor("start")}
        />
        <Field
          label={t("end")}
          hint={t("endHint")}
          name="end"
          type="datetime-local"
          defaultValue={lecture?.scheduled_end ? toLocalInput(lecture.scheduled_end) : undefined}
          error={errorFor("end")}
        />
        <div className="flex flex-col gap-1.5">
          <label htmlFor={languageId} className="text-sm font-medium">
            {t("language")}
          </label>
          <Select
            id={languageId}
            name="language"
            defaultValue={lecture?.source_language ?? "fr"}
            key={languages.data ? "loaded" : "loading"}
          >
            {(languages.data ?? [{ code: lecture?.source_language ?? "fr", native_name: "" }]).map(
              (lang) => (
                <option key={lang.code} value={lang.code}>
                  {lang.native_name || lang.code}
                </option>
              ),
            )}
          </Select>
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={descriptionId} className="text-sm font-medium">
            {t("description")}
          </label>
          <Textarea
            id={descriptionId}
            name="description"
            defaultValue={lecture?.description}
            maxLength={4000}
          />
        </div>
        <div className="flex gap-3">
          <Button type="submit" disabled={pending}>
            {lecture ? t("save") : t("create")}
          </Button>
          <Button asChild variant="outline">
            <Link href={cancelHref}>{t("cancel")}</Link>
          </Button>
        </div>
      </form>
      {error && <Alert tone="error">{te(error)}</Alert>}
    </div>
  );
}

export function NewLecture({ courseId }: { courseId: string }) {
  const t = useTranslations("courses");
  const te = useTranslations("errors");
  const course = useCourse(courseId);
  if (course.isPending) return <p role="status">{t("loading")}</p>;
  if (isNotFound(course.error)) return <NotFoundPanel />;
  if (course.isError) return <Alert tone="error">{te("generic")}</Alert>;
  if (!course.data.viewer.can_manage) return <NotFoundPanel showJoin={false} />;
  return <LectureForm courseId={courseId} courseTitle={course.data.title} />;
}

export function EditLecture({ lectureId }: { lectureId: string }) {
  const t = useTranslations("courses");
  const te = useTranslations("errors");
  const lecture = useLecture(lectureId);
  if (lecture.isPending) return <p role="status">{t("loading")}</p>;
  if (isNotFound(lecture.error)) return <NotFoundPanel />;
  if (lecture.isError) return <Alert tone="error">{te("generic")}</Alert>;
  if (!lecture.data.viewer.can_manage) return <NotFoundPanel showJoin={false} />;
  return (
    <LectureForm
      courseId={lecture.data.course_id}
      courseTitle={lecture.data.course_title}
      lecture={lecture.data}
    />
  );
}
