"use client";

import type { AnalyticsDashboard } from "@lecture-assistant/api-client";
import { useFormatter, useTranslations } from "next-intl";
import Link from "next/link";
import { useId, useState } from "react";

import { Alert } from "@/components/ui/alert";
import { Select } from "@/components/ui/input";
import { RANGES, type RangeDays, useDashboard } from "@/lib/activity";

import { BarChart } from "./bar-chart";

/** /admin/analytics: platform figures from the rollups (blueprint section 11). */
export function DashboardPage() {
  const t = useTranslations("analytics");
  const te = useTranslations("errors");
  const format = useFormatter();
  const [days, setDays] = useState<RangeDays>(30);
  const rangeId = useId();
  const dashboard = useDashboard(days);

  return (
    <div className="flex max-w-5xl flex-col gap-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-1">
          <h1 className="text-2xl font-semibold">{t("title")}</h1>
          {dashboard.data && (
            <p className="text-sm text-muted-foreground">
              {t("range", {
                from: format.dateTime(new Date(dashboard.data.from_day), { dateStyle: "medium" }),
                to: format.dateTime(new Date(dashboard.data.to_day), { dateStyle: "medium" }),
              })}{" "}
              {dashboard.data.computed_at
                ? t("updated", {
                    time: format.dateTime(new Date(dashboard.data.computed_at), {
                      dateStyle: "medium",
                      timeStyle: "short",
                    }),
                  })
                : t("notComputed")}
            </p>
          )}
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor={rangeId} className="text-sm font-medium">
            {t("period")}
          </label>
          <Select
            id={rangeId}
            value={days}
            onChange={(event) => setDays(Number(event.target.value) as RangeDays)}
          >
            {RANGES.map((range) => (
              <option key={range} value={range}>
                {t("lastDays", { count: range })}
              </option>
            ))}
          </Select>
        </div>
      </header>
      {dashboard.isPending ? (
        <p role="status">{t("loading")}</p>
      ) : dashboard.isError ? (
        <Alert tone="error">{te("generic")}</Alert>
      ) : (
        <Dashboard data={dashboard.data} />
      )}
    </div>
  );
}

function Kpi({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-col gap-1 rounded-lg border bg-card p-4">
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="text-2xl font-semibold tabular-nums">{value}</dd>
    </div>
  );
}

function Facts({ title, items }: { title: string; items: [string, string][] }) {
  return (
    <section aria-label={title} className="flex flex-col gap-2 rounded-lg border bg-card p-4">
      <h2 className="font-semibold">{title}</h2>
      <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-sm">
        {items.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="text-right tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function Table({
  caption,
  head,
  rows,
  empty,
}: {
  caption: string;
  head: string[];
  rows: { key: string; cells: React.ReactNode[] }[];
  empty: string;
}) {
  return (
    <section className="flex flex-col gap-2 overflow-x-auto rounded-lg border bg-card p-4">
      <table className="w-full text-left text-sm">
        <caption className="mb-2 text-left font-semibold">{caption}</caption>
        <thead>
          <tr className="border-b">
            {head.map((label, index) => (
              <th
                key={label}
                scope="col"
                className={`py-1 font-medium ${index ? "text-right" : ""}`}
              >
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 ? (
            <tr>
              <td colSpan={head.length} className="py-2 text-muted-foreground">
                {empty}
              </td>
            </tr>
          ) : (
            rows.map((row) => (
              <tr key={row.key} className="border-b last:border-0">
                {row.cells.map((cell, index) => (
                  <td key={index} className={`py-1 ${index ? "text-right tabular-nums" : ""}`}>
                    {cell}
                  </td>
                ))}
              </tr>
            ))
          )}
        </tbody>
      </table>
    </section>
  );
}

function Dashboard({ data }: { data: AnalyticsDashboard }) {
  const t = useTranslations("analytics");
  const format = useFormatter();
  const n = (value: number) => format.number(value, { maximumFractionDigits: 1 });
  const pct = (value: number | null) => (value === null ? "—" : `${n(value)} %`);
  const maybe = (value: number | null, unit = "") => (value === null ? "—" : `${n(value)}${unit}`);
  const week = (day: string) =>
    format.dateTime(new Date(`${day}T12:00:00`), { day: "numeric", month: "short" });
  const bars = (pick: (w: AnalyticsDashboard["weeks"][number]) => number) =>
    data.weeks.map((w) => ({ key: w.week_start, label: week(w.week_start), value: pick(w) }));

  return (
    <>
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Kpi label={t("kpi.active7")} value={n(data.kpis.active_users_7d)} />
        <Kpi label={t("kpi.active30")} value={n(data.kpis.active_users_30d)} />
        <Kpi label={t("kpi.liveHours")} value={n(data.kpis.live_hours)} />
        <Kpi label={t("kpi.materials")} value={n(data.kpis.materials_published)} />
        <Kpi label={t("kpi.aiSuccess")} value={pct(data.kpis.ai_success_rate)} />
      </dl>

      <section aria-label={t("byWeek")} className="grid gap-3 md:grid-cols-2">
        <BarChart title={t("chart.activeUsers")} bars={bars((w) => w.active_users)} format={n} />
        <BarChart title={t("chart.liveHours")} bars={bars((w) => w.live_hours)} format={n} />
        <BarChart title={t("chart.reviews")} bars={bars((w) => w.flashcard_reviews)} format={n} />
        <BarChart title={t("chart.registrations")} bars={bars((w) => w.registrations)} format={n} />
      </section>

      <div className="grid gap-3 md:grid-cols-2">
        <Facts
          title={t("users.title")}
          items={[
            [t("users.total"), n(data.users.total)],
            [t("users.registrations"), n(data.users.registrations)],
            [t("users.session"), maybe(data.users.average_session_minutes, " min")],
            [t("users.failedLogins"), pct(data.users.failed_login_rate)],
          ]}
        />
        <Facts
          title={t("learning.title")}
          items={[
            [t("learning.reviews"), n(data.learning.flashcard_reviews)],
            [t("learning.perStudent"), maybe(data.learning.reviews_per_active_student)],
            [t("learning.decks"), n(data.learning.decks_completed)],
            [t("learning.return"), pct(data.learning.return_rate_7d)],
          ]}
        />
        <Facts
          title={t("materials.title")}
          items={[
            [t("materials.notesOpened"), n(data.materials.notes_opened)],
            [t("materials.readRate"), pct(data.materials.notes_read_rate)],
            [t("materials.summaries"), n(data.materials.summaries_viewed)],
            [t("materials.transcripts"), n(data.materials.transcript_views)],
            [t("materials.flashcards"), n(data.materials.flashcards_opened)],
          ]}
        />
        <Facts
          title={t("teachers.title")}
          items={[
            [t("teachers.lectures"), n(data.teachers.lectures_recorded)],
            [t("teachers.hours"), n(data.teachers.recording_hours)],
            [t("teachers.published"), n(data.teachers.transcripts_published)],
            [t("teachers.lag"), maybe(data.teachers.median_publish_lag_minutes, " min")],
            [t("teachers.corrections"), pct(data.teachers.correction_rate)],
            [t("teachers.gaps"), n(data.teachers.recording_gaps)],
          ]}
        />
      </div>

      <Table
        caption={t("courses.title")}
        head={[
          t("courses.course"),
          t("courses.active"),
          t("courses.liveHours"),
          t("courses.notesRead"),
          t("courses.reviews"),
        ]}
        empty={t("none")}
        rows={data.top_courses.map((course) => ({
          key: course.course_id,
          cells: [
            <Link
              key="title"
              href={`/courses/${course.course_id}`}
              className="underline underline-offset-4"
            >
              {course.title}
            </Link>,
            n(course.active_users),
            n(course.live_hours),
            n(course.notes_read),
            n(course.flashcard_reviews),
          ],
        }))}
      />
      <Table
        caption={t("lectures.title")}
        head={[
          t("lectures.lecture"),
          t("lectures.opens"),
          t("lectures.viewers"),
          t("lectures.peak"),
          t("lectures.attendance"),
          t("lectures.notes"),
          t("lectures.reviews"),
        ]}
        empty={t("none")}
        rows={data.top_lectures.map((lecture) => ({
          key: lecture.lecture_id,
          cells: [
            <span key="title">
              <Link
                href={`/lectures/${lecture.lecture_id}`}
                className="underline underline-offset-4"
              >
                {lecture.title}
              </Link>
              <span className="block text-xs text-muted-foreground">{lecture.course_title}</span>
            </span>,
            n(lecture.opens),
            n(lecture.live_viewers),
            n(lecture.live_peak),
            pct(lecture.attendance_rate),
            n(lecture.notes_opened),
            n(lecture.flashcard_reviews),
          ],
        }))}
      />
      <div className="grid gap-3 md:grid-cols-2">
        <Table
          caption={t("languages.title")}
          head={[t("languages.language"), t("languages.viewers"), t("languages.switches")]}
          empty={t("none")}
          rows={data.languages.map((row) => ({
            key: row.language,
            cells: [row.language.toUpperCase(), n(row.live_viewers), n(row.switches_to)],
          }))}
        />
        <Table
          caption={t("ai.title")}
          head={[t("ai.kind"), t("ai.succeeded"), t("ai.failed"), t("ai.rate"), t("ai.median")]}
          empty={t("none")}
          rows={data.ai.jobs.map((job) => ({
            key: job.kind,
            cells: [
              t(`ai.kinds.${job.kind}` as "ai.kinds.final_transcript"),
              n(job.succeeded),
              n(job.failed),
              pct(job.success_rate),
              maybe(job.median_seconds, " s"),
            ],
          }))}
        />
      </div>
      <p className="text-sm text-muted-foreground">
        {t("tokens", { input: n(data.ai.input_tokens), output: n(data.ai.output_tokens) })}{" "}
        {t("privacy")}
      </p>
    </>
  );
}
