"use client";

import type { MyActivity } from "@lecture-assistant/api-client";
import { useFormatter, useTranslations } from "next-intl";
import Link from "next/link";
import { useState } from "react";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useMyActivity } from "@/lib/activity";
import { useAuth } from "@/lib/auth/session";

import { BarChart } from "./bar-chart";

/** /activity: my own study activity, and a download of everything analytics holds about me. */
export function ActivityPage() {
  const t = useTranslations("activity");
  const te = useTranslations("errors");
  const activity = useMyActivity();
  return (
    <div className="flex max-w-3xl flex-col gap-6">
      <header className="flex flex-col gap-1">
        <h1 className="text-2xl font-semibold">{t("title")}</h1>
        <p className="text-sm text-muted-foreground">{t("intro")}</p>
      </header>
      {activity.isPending ? (
        <p role="status">{t("loading")}</p>
      ) : activity.isError ? (
        <Alert tone="error">{te("generic")}</Alert>
      ) : (
        <Activity data={activity.data} />
      )}
      <Download />
    </div>
  );
}

function Activity({ data }: { data: MyActivity }) {
  const t = useTranslations("activity");
  const format = useFormatter();
  const n = (value: number) => format.number(value, { maximumFractionDigits: 1 });
  const day = (value: string) =>
    format.dateTime(new Date(`${value}T12:00:00`), { day: "numeric", month: "short" });
  const stats: [string, string][] = [
    [t("liveMinutes"), n(data.live_minutes)],
    [t("lectures"), n(data.lectures_attended)],
    [t("notesRead"), n(data.notes_read)],
    [t("reviews"), n(data.flashcard_reviews)],
    [t("due"), n(data.cards_due)],
    [t("streak"), t("days", { count: data.streak_days })],
  ];
  return (
    <>
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-3">
        {stats.map(([label, value]) => (
          <div key={label} className="flex flex-col gap-1 rounded-lg border bg-card p-4">
            <dt className="text-sm text-muted-foreground">{label}</dt>
            <dd className="text-2xl font-semibold tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      <div className="grid gap-3 md:grid-cols-2">
        <BarChart
          title={t("chartReviews")}
          period="day"
          format={n}
          bars={data.days.map((d) => ({
            key: d.day,
            label: day(d.day),
            value: d.flashcard_reviews,
          }))}
        />
        <BarChart
          title={t("chartLive")}
          period="day"
          format={n}
          bars={data.days.map((d) => ({ key: d.day, label: day(d.day), value: d.live_minutes }))}
        />
      </div>
      <section aria-labelledby="activity-courses" className="flex flex-col gap-2">
        <h2 id="activity-courses" className="text-lg font-semibold">
          {t("courses")}
        </h2>
        {data.courses.length === 0 ? (
          <p className="text-muted-foreground">{t("empty")}</p>
        ) : (
          <ul className="flex flex-col gap-2">
            {data.courses.map((course) => (
              <li key={course.course_id} className="rounded-lg border p-3">
                <Link
                  href={`/courses/${course.course_id}`}
                  className="font-medium underline underline-offset-4"
                >
                  {course.title}
                </Link>
                <p className="text-sm text-muted-foreground">
                  {t("courseLine", {
                    lectures: course.lectures_attended,
                    minutes: n(course.live_minutes),
                    notes: course.notes_read,
                    reviews: course.flashcard_reviews,
                  })}
                </p>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

function Download() {
  const t = useTranslations("activity");
  const te = useTranslations("errors");
  const { client } = useAuth();
  const [failed, setFailed] = useState(false);
  async function download() {
    setFailed(false);
    const { data, response } = await client.GET("/api/v1/me/activity/export");
    if (!response.ok || !data) {
      setFailed(true);
      return;
    }
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = "my-activity.json";
    link.click();
    URL.revokeObjectURL(url);
  }
  return (
    <section aria-labelledby="activity-download" className="flex flex-col gap-2">
      <h2 id="activity-download" className="text-lg font-semibold">
        {t("downloadTitle")}
      </h2>
      <p className="text-sm text-muted-foreground">{t("downloadHelp")}</p>
      <Button variant="outline" className="self-start" onClick={() => void download()}>
        {t("download")}
      </Button>
      {failed && <Alert tone="error">{te("generic")}</Alert>}
    </section>
  );
}
