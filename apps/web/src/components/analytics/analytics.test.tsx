import type { AnalyticsDashboard, MyActivity } from "@lecture-assistant/api-client";
import { act, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { afterEach, describe, expect, it, vi } from "vitest";

import en from "@/../messages/en.json";
import type { Analytics } from "@/lib/analytics";
import { createMemoryStore } from "@/lib/auth/token-store";
import { useReadingTime } from "@/lib/track";
import { fakeApi } from "@/test/fake-api";
import { renderWithProviders } from "@/test/render";

import * as context from "@/lib/analytics-context";
import { ActivityPage } from "./activity-page";
import { BarChart, niceMax } from "./bar-chart";
import { DashboardPage } from "./dashboard-page";

const COURSE = "00000000-0000-4000-8000-00000000c001";
const LECTURE = "00000000-0000-4000-8000-00000000l001".replace("l", "a");

function dashboard(): AnalyticsDashboard {
  return {
    from_day: "2026-11-10",
    to_day: "2026-12-09",
    computed_at: "2026-12-09T09:07:00Z",
    kpis: {
      active_users_7d: 42,
      active_users_30d: 80,
      live_hours: 12.5,
      materials_published: 3,
      ai_success_rate: 96.2,
    },
    weeks: [
      {
        week_start: "2026-11-30",
        registrations: 4,
        active_users: 20.5,
        live_hours: 6,
        flashcard_reviews: 120,
        lectures_recorded: 2,
      },
      {
        week_start: "2026-12-07",
        registrations: 1,
        active_users: 25,
        live_hours: 6.5,
        flashcard_reviews: 90,
        lectures_recorded: 1,
      },
    ],
    users: { total: 150, registrations: 5, average_session_minutes: 18.2, failed_login_rate: 3.1 },
    materials: {
      notes_opened: 60,
      notes_read: 45,
      notes_read_rate: 75,
      summaries_viewed: 20,
      transcript_views: 33,
      flashcards_opened: 41,
    },
    learning: {
      flashcard_reviews: 210,
      reviews_per_active_student: 4.2,
      decks_completed: 7,
      return_rate_7d: 64,
    },
    teachers: {
      lectures_recorded: 3,
      recording_hours: 4.5,
      transcripts_published: 3,
      median_publish_lag_minutes: 95,
      correction_rate: 2.4,
      recording_gaps: 0,
    },
    languages: [{ language: "ar", live_viewers: 14, switches_to: 6 }],
    ai: {
      jobs: [
        {
          kind: "final_transcript",
          succeeded: 25,
          failed: 1,
          success_rate: 96.2,
          median_seconds: 140,
        },
      ],
      input_tokens: 5600,
      output_tokens: 2659,
    },
    top_courses: [
      {
        course_id: COURSE,
        title: "Algèbre linéaire",
        active_users: 90,
        live_hours: 10,
        notes_read: 30,
        flashcard_reviews: 150,
      },
    ],
    top_lectures: [
      {
        lecture_id: LECTURE,
        course_title: "Algèbre linéaire",
        title: "Espaces vectoriels",
        opens: 50,
        live_viewers: 18,
        live_peak: 16,
        attendance_rate: 72,
        notes_opened: 40,
        flashcard_reviews: 100,
      },
    ],
  };
}

function auth(routes: Parameters<typeof fakeApi>[0]) {
  const api = fakeApi(routes);
  const store = createMemoryStore({
    accessToken: "token",
    refreshToken: "r",
    expiresAt: Date.now() + 3_600_000,
  });
  return { api, auth: { store, client: api.client } };
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("DashboardPage", () => {
  it("shows the KPI row, weekly charts and top tables, and changes the period", async () => {
    const { api, auth: options } = auth({
      "GET /api/v1/admin/analytics/dashboard": () => ({ body: dashboard() }),
    });
    renderWithProviders(<DashboardPage />, { auth: options });

    expect(await screen.findByText("Active users, 7 days")).toBeInTheDocument();
    expect(screen.getByText("42")).toBeInTheDocument();
    expect(screen.getAllByText("96.2 %")).toHaveLength(2); // KPI and the AI table
    expect(screen.getByRole("figure", { name: "Flashcards rated" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Dec 7: 90" })).toBeInTheDocument();
    const lectures = screen.getByRole("table", { name: "Most viewed lectures" });
    expect(within(lectures).getByRole("link", { name: "Espaces vectoriels" })).toHaveAttribute(
      "href",
      `/lectures/${LECTURE}`,
    );
    expect(within(lectures).getByText("72 %")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "AI jobs" })).toHaveTextContent("Final transcript");

    await userEvent.selectOptions(screen.getByLabelText("Period"), "90");
    await waitFor(() =>
      expect(api.calls.at(-1)?.path).toBe("/api/v1/admin/analytics/dashboard?days=90"),
    );
  });
});

describe("ActivityPage", () => {
  const activity: MyActivity = {
    live_minutes: 95,
    lectures_attended: 3,
    notes_read: 4,
    flashcard_reviews: 37,
    cards_due: 5,
    streak_days: 3,
    days: Array.from({ length: 30 }, (_, i) => ({
      day: `2026-11-${String(10 + (i % 20)).padStart(2, "0")}`,
      live_minutes: i === 29 ? 40 : 0,
      notes_read: 0,
      flashcard_reviews: i === 29 ? 12 : 0,
    })),
    courses: [
      {
        course_id: COURSE,
        title: "Algèbre linéaire",
        lectures_attended: 3,
        live_minutes: 95,
        notes_read: 4,
        flashcard_reviews: 37,
      },
    ],
  };

  it("shows my own figures and downloads my data", async () => {
    const created = vi.fn(() => "blob:activity");
    vi.stubGlobal(
      "URL",
      Object.assign(URL, { createObjectURL: created, revokeObjectURL: vi.fn() }),
    );
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const { api, auth: options } = auth({
      "GET /api/v1/me/activity": () => ({ body: activity }),
      "GET /api/v1/me/activity/export": () => ({ body: { events: [], flashcard_reviews: [] } }),
    });
    renderWithProviders(<ActivityPage />, { auth: options });

    expect(await screen.findByText("Flashcards rated")).toBeInTheDocument();
    expect(screen.getByText("37")).toBeInTheDocument();
    expect(screen.getByText("3 days")).toBeInTheDocument();
    expect(
      screen.getByText(/3 lectures live · 95 min · 4 notes read · 37 ratings/),
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Download my data" }));
    await waitFor(() => expect(click).toHaveBeenCalled());
    expect(api.calls.some((call) => call.path === "/api/v1/me/activity/export")).toBe(true);
    expect(created).toHaveBeenCalled();
    vi.unstubAllGlobals();
  });
});

describe("BarChart", () => {
  it("rounds the axis to a readable maximum", () => {
    expect([niceMax(0), niceMax(7), niceMax(12), niceMax(130), niceMax(0.4)]).toEqual([
      1, 10, 20, 200, 0.5,
    ]);
  });

  it("labels every bar and offers the numbers as a table", async () => {
    render(
      <NextIntlClientProvider locale="en" messages={en} timeZone="UTC">
        <BarChart
          title="Ratings"
          bars={[
            { key: "a", label: "1 Dec", value: 3 },
            { key: "b", label: "8 Dec", value: 0 },
          ]}
        />
      </NextIntlClientProvider>,
    );
    const bar = screen.getByRole("img", { name: "1 Dec: 3" });
    act(() => bar.focus());
    expect(screen.getByText("Week starting")).not.toBeVisible();
    await userEvent.click(screen.getByText("Show as a table"));
    expect(screen.getByRole("cell", { name: "8 Dec" })).toBeVisible();
  });
});

describe("useReadingTime", () => {
  it("reports visible reading seconds once when the notes are left", () => {
    vi.useFakeTimers();
    const track = vi.fn();
    vi.spyOn(context, "useOptionalAnalytics").mockReturnValue({
      track,
      flushWithBeacon: vi.fn(),
    } as unknown as Analytics);
    const now = vi.spyOn(performance, "now").mockReturnValue(1000);
    const { rerender } = renderHook(
      ({ enabled }) => useReadingTime({ lecture_id: LECTURE }, enabled),
      { initialProps: { enabled: true } },
    );
    now.mockReturnValue(46_000);
    rerender({ enabled: false });
    expect(track).toHaveBeenCalledTimes(1);
    expect(track).toHaveBeenCalledWith(
      "notes.read",
      { seconds: 45, scroll_pct: 100 },
      { course_id: undefined, lecture_id: LECTURE },
    );
    vi.useRealTimers();
  });
});
