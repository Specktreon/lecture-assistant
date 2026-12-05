"use client";

import type { CourseOut, CourseStatus, TeacherRole } from "@lecture-assistant/api-client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useId, useState, type FormEvent } from "react";

import { useSubmit } from "@/components/auth/use-submit";
import { Chip } from "@/components/courses/shared";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Select, Textarea } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/session";
import { formatJoinCode, useCourses } from "@/lib/courses";

type Run = (action: () => Promise<{ error?: unknown; response: Response }>) => Promise<boolean>;

function useTeachers() {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["admin", "users", "teachers"],
    queryFn: async () =>
      (
        await client.GET("/api/v1/admin/users", {
          params: { query: { role: "teacher", status: "active", limit: 100 } },
        })
      ).data?.items ?? [],
  });
}

/** /admin/courses: create courses, assign teachers, archive and restore (blueprint C1, C3). */
export function CoursesAdmin() {
  const t = useTranslations("admin.courses");
  const te = useTranslations("errors");
  const [status, setStatus] = useState<CourseStatus>("active");
  const courses = useCourses(status);
  const queryClient = useQueryClient();
  const { error, run } = useSubmit();
  const statusId = useId();

  const mutate: Run = async (action) => {
    const ok = await run(async () => {
      const { error: failure, response } = await action();
      return response.ok ? undefined : (failure ?? {});
    });
    if (ok) await queryClient.invalidateQueries({ queryKey: ["courses"] });
    return ok;
  };

  return (
    <div className="flex flex-col gap-10">
      <h1 className="text-2xl font-semibold">{t("title")}</h1>
      <CreateCourse />
      <section aria-labelledby="all-courses-heading" className="flex flex-col gap-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <h2 id="all-courses-heading" className="text-lg font-semibold">
            {t("listTitle")}
          </h2>
          <div className="flex flex-col gap-1.5">
            <label htmlFor={statusId} className="text-sm font-medium">
              {t("show")}
            </label>
            <Select
              id={statusId}
              value={status}
              onChange={(event) => setStatus(event.target.value as CourseStatus)}
            >
              <option value="active">{t("active")}</option>
              <option value="archived">{t("archivedList")}</option>
            </Select>
          </div>
        </div>
        {error && <Alert tone="error">{te(error)}</Alert>}
        {courses.isPending && <p role="status">{t("loading")}</p>}
        {courses.isError && <Alert tone="error">{te("generic")}</Alert>}
        {courses.data?.items.length === 0 && <p>{t("none")}</p>}
        {courses.data && courses.data.items.length > 0 && (
          <ul className="flex flex-col gap-4">
            {courses.data.items.map((course) => (
              <CourseRow key={course.id} course={course} mutate={mutate} />
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function CreateCourse() {
  const t = useTranslations("admin.courses");
  const te = useTranslations("errors");
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const { pending, error, run } = useSubmit();
  const [created, setCreated] = useState<CourseOut | null>(null);
  const [titleError, setTitleError] = useState(false);
  const descriptionId = useId();

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const title = String(form.get("title") ?? "").trim();
    setCreated(null);
    setTitleError(!title);
    if (!title) return;
    let course: CourseOut | undefined;
    await run(async () => {
      const { data, error: failure } = await client.POST("/api/v1/courses", {
        body: {
          title,
          code: String(form.get("code") ?? "").trim(),
          description: String(form.get("description") ?? "").trim(),
        },
      });
      course = data;
      return data ? undefined : (failure ?? {});
    });
    if (course) {
      setCreated(course);
      formElement.reset();
      await queryClient.invalidateQueries({ queryKey: ["courses"] });
    }
  }

  return (
    <section aria-labelledby="create-course-heading" className="flex max-w-xl flex-col gap-4">
      <h2 id="create-course-heading" className="text-lg font-semibold">
        {t("createTitle")}
      </h2>
      <form onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
        <Field
          label={t("name")}
          name="title"
          maxLength={200}
          required
          error={titleError ? t("nameRequired") : null}
        />
        <Field label={t("code")} hint={t("codeHint")} name="code" maxLength={40} />
        <div className="flex flex-col gap-1.5">
          <label htmlFor={descriptionId} className="text-sm font-medium">
            {t("description")}
          </label>
          <Textarea id={descriptionId} name="description" maxLength={4000} />
        </div>
        <div>
          <Button type="submit" disabled={pending}>
            {t("create")}
          </Button>
        </div>
      </form>
      {error && <Alert tone="error">{te(error)}</Alert>}
      {created && (
        <Alert tone="success">
          {t("created", { title: created.title, code: formatJoinCode(created.join_code ?? "") })}
        </Alert>
      )}
    </section>
  );
}

function CourseRow({ course, mutate }: { course: CourseOut; mutate: Run }) {
  const t = useTranslations("admin.courses");
  const tc = useTranslations("courses");
  const { client } = useAuth();
  const teachers = useTeachers();
  const teacherId = useId();
  const roleId = useId();
  const path = { course_id: course.id };
  const archived = course.status === "archived";
  const assigned = new Set(course.teachers.map((teacher) => teacher.id));
  const candidates = (teachers.data ?? []).filter((user) => !assigned.has(user.id));

  return (
    <li className="flex flex-col gap-3 rounded-lg border p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <Link href={`/courses/${course.id}`} className="font-medium underline underline-offset-4">
            {course.title}
          </Link>
          {course.code && <span className="text-sm text-muted-foreground">{course.code}</span>}
          {archived && <Chip kind="courseArchived">{tc("archived")}</Chip>}
        </div>
        <div className="flex items-center gap-3 text-sm text-muted-foreground">
          <span>{t("students", { count: course.student_count ?? 0 })}</span>
          <Button
            variant="outline"
            className="h-8"
            aria-label={
              archived
                ? t("restoreNamed", { title: course.title })
                : t("archiveNamed", { title: course.title })
            }
            onClick={() =>
              void mutate(() =>
                client.PATCH("/api/v1/courses/{course_id}", {
                  params: { path },
                  body: { status: archived ? "active" : "archived" },
                }),
              )
            }
          >
            {archived ? t("restore") : t("archive")}
          </Button>
        </div>
      </div>
      <div className="flex flex-col gap-2">
        <h3 className="text-sm font-semibold">{t("teachers")}</h3>
        {course.teachers.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t("noTeachers")}</p>
        ) : (
          <ul className="flex flex-wrap gap-2">
            {course.teachers.map((teacher) => (
              <li
                key={teacher.id}
                className="flex items-center gap-1 rounded-full border px-2 py-0.5 text-sm"
              >
                <span>
                  {teacher.full_name} · {t(`role.${teacher.role}`)}
                </span>
                <button
                  type="button"
                  className="rounded-full px-1 hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
                  aria-label={t("unassign", { name: teacher.full_name, title: course.title })}
                  onClick={() =>
                    void mutate(() =>
                      client.DELETE("/api/v1/courses/{course_id}/teachers/{user_id}", {
                        params: { path: { ...path, user_id: teacher.id } },
                      }),
                    )
                  }
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
        )}
        {candidates.length > 0 && (
          <form
            className="flex flex-wrap items-center gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              const form = new FormData(event.currentTarget);
              const userId = String(form.get("teacher"));
              const role = form.get("role") as TeacherRole;
              void mutate(() =>
                client.PUT("/api/v1/courses/{course_id}/teachers/{user_id}", {
                  params: { path: { ...path, user_id: userId } },
                  body: { role },
                }),
              );
            }}
          >
            <label htmlFor={teacherId} className="sr-only">
              {t("teacherFor", { title: course.title })}
            </label>
            <Select id={teacherId} name="teacher" className="h-8">
              {candidates.map((user) => (
                <option key={user.id} value={user.id}>
                  {user.full_name || user.email}
                </option>
              ))}
            </Select>
            <label htmlFor={roleId} className="sr-only">
              {t("roleLabel")}
            </label>
            <Select id={roleId} name="role" className="h-8" defaultValue="owner">
              <option value="owner">{t("role.owner")}</option>
              <option value="assistant">{t("role.assistant")}</option>
            </Select>
            <Button type="submit" variant="outline" className="h-8">
              {t("assign")}
            </Button>
          </form>
        )}
        {teachers.data && teachers.data.length === 0 && (
          <p className="text-sm text-muted-foreground">
            {t.rich("inviteTeachers", {
              link: (chunks) => (
                <Link href="/admin/users" className="underline underline-offset-4">
                  {chunks}
                </Link>
              ),
            })}
          </p>
        )}
      </div>
    </li>
  );
}
