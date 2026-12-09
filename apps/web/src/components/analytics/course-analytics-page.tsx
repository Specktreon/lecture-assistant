"use client";

import type { CourseAnalytics } from "@lecture-assistant/api-client";
import { useFormatter, useTranslations } from "next-intl";
import Link from "next/link";
import { useId, useState } from "react";

import { NotFoundPanel } from "@/components/courses/shared";
import { Alert } from "@/components/ui/alert";
import { Select } from "@/components/ui/input";
import { RANGES, type RangeDays, useCourseAnalytics } from "@/lib/activity";
import { isNotFound, useCourse } from "@/lib/courses";

import { BarChart } from "./bar-chart";
import { Kpi, Table } from "./parts";

/** /courses/{id}/analytics: how the course's students use it, for its teachers. */
export function CourseAnalyticsPage({ courseId }: { courseId: string }) {
  const t = useTranslations("courseAnalytics");
  const ta = useTranslations("analytics");
  const te = useTranslations("errors");
  const [days, setDays] = useState<RangeDays>(30);
  const rangeId = useId();
  const course = useCourse(courseId);
  const analytics = useCourseAnalytics(courseId, days);

  if (isNotFound(course.error) || isNotFound(analytics.error)) return <NotFoundPanel />;

  return (
    <div className="flex max-w-5xl flex-col gap-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-1">
          <p className="text-sm">
            <Link href={`/courses/${courseId}`} className="underline underline-offset-4">
              {t("back")}
            </Link>
          </p>
          <h1 className="text-2xl font-semibold">
            {t("title", { course: course.data?.title ?? "" })}
          </h1>
          <p className="text-sm text-muted-foreground">{t("intro")}</p>
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor={rangeId} className="text-sm font-medium">
            {ta("period")}
          </label>
          <Select
            id={rangeId}
            value={days}
            onChange={(event) => setDays(Number(event.target.value) as RangeDays)}
          >
            {RANGES.map((range) => (
              <option key={range} value={range}>
                {ta("lastDays", { count: range })}
              </option>
            ))}
          </Select>
        </div>
      </header>
      {analytics.isPending ? (
        <p role="status">{ta("loading")}</p>
      ) : analytics.isError ? (
        <Alert tone="error">{te("generic")}</Alert>
      ) : (
        <Figures data={analytics.data} />
      )}
    </div>
  );
}

function Figures({ data }: { data: CourseAnalytics }) {
  const t = useTranslations("courseAnalytics");
  const format = useFormatter();
  const n = (value: number) => format.number(value, { maximumFractionDigits: 1 });
  const maybe = (value: number | null | undefined, unit = "") =>
    value === null || value === undefined ? "—" : `${n(value)}${unit}`;
  const week = (day: string) =>
    format.dateTime(new Date(`${day}T12:00:00`), { day: "numeric", month: "short" });
  const bars = (pick: (w: CourseAnalytics["weeks"][number]) => number) =>
    data.weeks.map((w) => ({ key: w.week_start, label: week(w.week_start), value: pick(w) }));
  const hidden = (
    <span className="text-muted-foreground">{t("fewer", { count: data.min_group })}</span>
  );

  return (
    <>
      {!data.enough_students && (
        <Alert>{t("tooFew", { count: data.min_group, enrolled: data.enrolled_students })}</Alert>
      )}
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Kpi label={t("enrolled")} value={n(data.enrolled_students)} />
        <Kpi label={t("liveHours")} value={maybe(data.live_hours)} />
        <Kpi label={t("notesRead")} value={maybe(data.notes_read)} />
        <Kpi label={t("reviews")} value={maybe(data.flashcard_reviews)} />
        <Kpi label={t("decks")} value={maybe(data.decks_completed)} />
      </dl>
      {data.enough_students && (
        <section aria-label={t("byWeek")} className="grid gap-3 md:grid-cols-2">
          <BarChart title={t("chartActive")} bars={bars((w) => w.active_users)} format={n} />
          <BarChart title={t("chartReviews")} bars={bars((w) => w.flashcard_reviews)} format={n} />
        </section>
      )}
      <Table
        caption={t("lectures")}
        head={[
          t("lecture"),
          t("opens"),
          t("viewers"),
          t("attendance"),
          t("notes"),
          t("ratings"),
          t("lag"),
        ]}
        empty={t("noLectures")}
        rows={data.lectures.map((lecture) => ({
          key: lecture.lecture_id,
          cells: [
            <span key="title" className="flex flex-col">
              <Link
                href={`/lectures/${lecture.lecture_id}`}
                className="underline underline-offset-4"
              >
                {lecture.title}
              </Link>
              <span className="text-xs text-muted-foreground">
                {format.dateTime(new Date(lecture.scheduled_start), { dateStyle: "medium" })}
              </span>
            </span>,
            ...(lecture.enough_data
              ? [
                  maybe(lecture.opens),
                  maybe(lecture.live_viewers),
                  maybe(lecture.attendance_rate, " %"),
                  maybe(lecture.notes_opened),
                  maybe(lecture.flashcard_reviews),
                ]
              : [hidden, "", "", "", ""]),
            maybe(lecture.publish_lag_minutes, " min"),
          ],
        }))}
      />
      <p className="text-sm text-muted-foreground">{t("privacy", { count: data.min_group })}</p>
    </>
  );
}
