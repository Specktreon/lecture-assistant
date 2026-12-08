"use client";

import type { CourseOut } from "@lecture-assistant/api-client";
import { useFormatter, useTranslations } from "next-intl";
import Link from "next/link";

import { Alert } from "@/components/ui/alert";
import { useCourses, useLectures } from "@/lib/courses";

/** Staff choose an assigned course and lecture before opening its recorder. */
export function RecorderSelector() {
  const t = useTranslations("recorder");
  const te = useTranslations("errors");
  const courses = useCourses();
  const available = courses.data?.items.filter((course) => course.viewer.can_manage) ?? [];
  return (
    <div className="flex max-w-3xl flex-col gap-6">
      <h1 className="text-2xl font-semibold">{t("selectTitle")}</h1>
      <p>{t("selectHint")}</p>
      {courses.isPending && <p role="status">{t("loading")}</p>}
      {courses.isError && <Alert tone="error">{te("generic")}</Alert>}
      {courses.isSuccess && available.length === 0 && <p>{t("noCourses")}</p>}
      {available.map((course) => (
        <CourseLectures key={course.id} course={course} />
      ))}
    </div>
  );
}

function CourseLectures({ course }: { course: CourseOut }) {
  const t = useTranslations("recorder");
  const te = useTranslations("errors");
  const format = useFormatter();
  const lectures = useLectures(course.id);
  return (
    <section aria-labelledby={`record-course-${course.id}`} className="flex flex-col gap-3">
      <h2 id={`record-course-${course.id}`} className="text-lg font-semibold">
        {course.title}
      </h2>
      {lectures.isPending && <p role="status">{t("loading")}</p>}
      {lectures.isError && <Alert tone="error">{te("generic")}</Alert>}
      {lectures.data?.items.length === 0 && <p>{t("noLectures")}</p>}
      <ul className="flex flex-col gap-2">
        {lectures.data?.items
          .filter((lecture) => lecture.viewer.can_manage && lecture.status !== "archived")
          .map((lecture) => (
            <li key={lecture.id}>
              <Link
                href={`/lectures/${lecture.id}/record`}
                className="flex flex-wrap items-center justify-between gap-3 rounded-lg border p-3 hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
              >
                <span>{lecture.title}</span>
                <span className="text-sm text-muted-foreground">
                  {format.dateTime(new Date(lecture.scheduled_start), {
                    dateStyle: "medium",
                    timeStyle: "short",
                  })}
                </span>
              </Link>
            </li>
          ))}
      </ul>
    </section>
  );
}
