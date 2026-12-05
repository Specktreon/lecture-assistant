"use client";

import { BookOpen } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";

import { EmptyState } from "@/components/empty-state";
import { Alert } from "@/components/ui/alert";
import { hasRole, useMe } from "@/lib/auth/session";
import { useCourses } from "@/lib/courses";

import { CourseCard } from "./course-card";
import { JoinCourseForm } from "./join-course-form";

/** /courses: the courses I teach or attend, and joining by code for students. */
export function MyCourses() {
  const t = useTranslations("courses");
  const te = useTranslations("errors");
  const { data: me } = useMe();
  const courses = useCourses();
  const isStudent = me ? hasRole(me, "student") : false;
  const isAdmin = me ? hasRole(me, "admin") : false;

  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">{t("title")}</h1>
        {isAdmin && (
          <Link href="/admin/courses" className="text-sm font-medium underline underline-offset-4">
            {t("manageAll")}
          </Link>
        )}
      </div>
      {isStudent && <JoinCourseForm />}
      <section aria-labelledby="courses-heading" className="flex flex-col gap-3">
        <h2 id="courses-heading" className="text-lg font-semibold">
          {t("listTitle")}
        </h2>
        {courses.isPending && <p role="status">{t("loading")}</p>}
        {courses.isError && <Alert tone="error">{te("generic")}</Alert>}
        {courses.data?.items.length === 0 && (
          <EmptyState
            icon={BookOpen}
            title={t("emptyTitle")}
            body={isStudent ? t("emptyStudent") : t("emptyOther")}
          />
        )}
        {courses.data && courses.data.items.length > 0 && (
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {courses.data.items.map((course) => (
              <li key={course.id}>
                <CourseCard course={course} />
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
