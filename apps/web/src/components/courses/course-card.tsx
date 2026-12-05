"use client";

import type { CourseOut } from "@lecture-assistant/api-client";
import { useFormatter, useTranslations } from "next-intl";
import Link from "next/link";

import { Chip } from "./shared";

export function CourseCard({ course }: { course: CourseOut }) {
  const t = useTranslations("courses");
  const format = useFormatter();
  const teachers = course.teachers.map((teacher) => teacher.full_name).filter(Boolean);

  return (
    <Link
      href={`/courses/${course.id}`}
      className="flex h-full flex-col gap-1 rounded-lg border p-4 hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
    >
      <span className="flex items-start justify-between gap-2">
        <span className="font-medium">{course.title}</span>
        {course.status === "archived" && <Chip kind="courseArchived">{t("archived")}</Chip>}
      </span>
      {course.code && <span className="text-sm text-muted-foreground">{course.code}</span>}
      {teachers.length > 0 && (
        <span className="text-sm text-muted-foreground">
          {t("taughtBy", { names: teachers.join(", ") })}
        </span>
      )}
      <span className="mt-2 text-sm">
        {course.next_lecture
          ? t("nextLecture", {
              title: course.next_lecture.title,
              when: format.dateTime(new Date(course.next_lecture.scheduled_start), {
                dateStyle: "medium",
                timeStyle: "short",
              }),
            })
          : t("noUpcoming")}
      </span>
    </Link>
  );
}
