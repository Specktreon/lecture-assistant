"use client";

import { BookOpen, GraduationCap } from "lucide-react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";

import { CourseCard } from "@/components/courses/course-card";
import { EmptyState } from "@/components/empty-state";
import { Alert } from "@/components/ui/alert";
import { hasRole, useMe } from "@/lib/auth/session";
import { upcomingLectures, useCourses } from "@/lib/courses";

/** Role-aware home: next lectures for students, courses for teachers, links for admins. */
export function Dashboard() {
  const t = useTranslations("dashboard");
  const format = useFormatter();
  const { data: me } = useMe();
  const courses = useCourses();
  if (!me) return null;
  const name = me.full_name || me.email;
  const items = courses.data?.items ?? [];
  const attending = items.filter((course) => course.viewer.is_enrolled);
  const teaching = items.filter((course) => course.viewer.is_teacher);
  const next = upcomingLectures(attending);

  return (
    <div className="flex flex-col gap-8">
      <h1 className="text-2xl font-semibold">{t("welcome", { name })}</h1>
      {me.roles.length === 0 && <Alert>{t("noRole")}</Alert>}
      {hasRole(me, "student") && (
        <section aria-labelledby="student-heading" className="flex flex-col gap-3">
          <h2 id="student-heading" className="text-lg font-semibold">
            {t("student.title")}
          </h2>
          {courses.isSuccess && attending.length === 0 && (
            <EmptyState
              icon={BookOpen}
              title={t("student.emptyTitle")}
              body={t("student.emptyBody")}
            />
          )}
          {attending.length > 0 && next.length === 0 && <p>{t("student.noUpcoming")}</p>}
          {next.length > 0 && (
            <ul className="flex flex-col gap-2">
              {next.map(({ course, lecture }) => (
                <li key={lecture.id}>
                  <Link
                    href={`/lectures/${lecture.id}`}
                    className="flex flex-col rounded-lg border p-3 hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
                  >
                    <span className="font-medium">{lecture.title}</span>
                    <span className="text-sm text-muted-foreground">
                      {course.title} ·{" "}
                      {format.dateTime(new Date(lecture.scheduled_start), {
                        dateStyle: "full",
                        timeStyle: "short",
                      })}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
          <p className="text-sm">
            <Link href="/courses#join" className="underline underline-offset-4">
              {t("student.join")}
            </Link>
          </p>
        </section>
      )}
      {hasRole(me, "teacher") && (
        <section aria-labelledby="teacher-heading" className="flex flex-col gap-3">
          <h2 id="teacher-heading" className="text-lg font-semibold">
            {t("teacher.title")}
          </h2>
          {courses.isSuccess && teaching.length === 0 && (
            <EmptyState
              icon={GraduationCap}
              title={t("teacher.emptyTitle")}
              body={t("teacher.emptyBody")}
            />
          )}
          {teaching.length > 0 && (
            <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {teaching.map((course) => (
                <li key={course.id}>
                  <CourseCard course={course} />
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
      {hasRole(me, "admin") && (
        <section aria-labelledby="admin-heading" className="flex flex-col gap-3">
          <h2 id="admin-heading" className="text-lg font-semibold">
            {t("admin.title")}
          </h2>
          <ul className="grid gap-3 sm:grid-cols-2">
            <li>
              <Link
                href="/admin/users"
                className="block rounded-lg border p-4 hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
              >
                <span className="font-medium">{t("admin.users")}</span>
                <span className="mt-1 block text-sm text-muted-foreground">
                  {t("admin.usersBody")}
                </span>
              </Link>
            </li>
            <li>
              <Link
                href="/admin/courses"
                className="block rounded-lg border p-4 hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
              >
                <span className="font-medium">{t("admin.courses")}</span>
                <span className="mt-1 block text-sm text-muted-foreground">
                  {t("admin.coursesBody")}
                </span>
              </Link>
            </li>
            <li>
              <Link
                href="/admin/audit-log"
                className="block rounded-lg border p-4 hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
              >
                <span className="font-medium">{t("admin.audit")}</span>
                <span className="mt-1 block text-sm text-muted-foreground">
                  {t("admin.auditBody")}
                </span>
              </Link>
            </li>
          </ul>
        </section>
      )}
    </div>
  );
}
