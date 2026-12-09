import type { CourseAnalytics } from "@lecture-assistant/api-client";
import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { createMemoryStore } from "@/lib/auth/token-store";
import { COURSE_ID, course } from "@/test/course-fixtures";
import { fakeApi } from "@/test/fake-api";
import { renderWithProviders } from "@/test/render";

import { CourseAnalyticsPage } from "./course-analytics-page";

const SHOWN = "00000000-0000-4000-8000-0000000000a1";
const HIDDEN = "00000000-0000-4000-8000-0000000000a2";

function analytics(overrides: Partial<CourseAnalytics> = {}): CourseAnalytics {
  return {
    course_id: COURSE_ID,
    from_day: "2026-11-10",
    to_day: "2026-12-09",
    computed_at: "2026-12-09T09:07:00Z",
    min_group: 5,
    enrolled_students: 24,
    enough_students: true,
    live_hours: 12.5,
    notes_read: 30,
    flashcard_reviews: 210,
    decks_completed: 4,
    weeks: [
      {
        week_start: "2026-11-30",
        active_users: 8,
        live_hours: 3,
        notes_read: 5,
        flashcard_reviews: 50,
      },
    ],
    lectures: [
      {
        lecture_id: SHOWN,
        title: "Espaces vectoriels",
        scheduled_start: "2026-12-01T09:00:00Z",
        enough_data: true,
        opens: 40,
        live_viewers: 18,
        live_peak: 16,
        attendance_rate: 75,
        notes_opened: 22,
        notes_read: 15,
        flashcard_reviews: 120,
        publish_lag_minutes: 95,
      },
      {
        lecture_id: HIDDEN,
        title: "Bases",
        scheduled_start: "2026-12-08T09:00:00Z",
        enough_data: false,
        opens: null,
        live_viewers: null,
        live_peak: null,
        attendance_rate: null,
        notes_opened: null,
        notes_read: null,
        flashcard_reviews: null,
        publish_lag_minutes: null,
      },
    ],
    ...overrides,
  };
}

function setup(data: CourseAnalytics) {
  const api = fakeApi({
    [`GET /api/v1/courses/${COURSE_ID}`]: () => ({ body: course() }),
    [`GET /api/v1/courses/${COURSE_ID}/analytics`]: () => ({ body: data }),
  });
  const store = createMemoryStore({
    accessToken: "token",
    refreshToken: "r",
    expiresAt: Date.now() + 3_600_000,
  });
  renderWithProviders(<CourseAnalyticsPage courseId={COURSE_ID} />, {
    auth: { store, client: api.client },
  });
}

describe("CourseAnalyticsPage", () => {
  it("shows course figures and hides lectures with too few students", async () => {
    setup(analytics());

    const table = await screen.findByRole("table", { name: "Lectures" });
    const [, shown, hidden] = within(table).getAllByRole("row") as [
      HTMLElement,
      HTMLElement,
      HTMLElement,
    ];
    expect(within(shown).getByText("75 %")).toBeInTheDocument();
    expect(within(shown).getByText("95 min")).toBeInTheDocument();
    expect(within(hidden).getByText("Fewer than 5 students")).toBeInTheDocument();
    expect(within(hidden).queryByText("0")).not.toBeInTheDocument();
    expect(screen.getByRole("figure", { name: "Flashcards rated" })).toBeInTheDocument();
  });

  it("explains why nothing is shown for a small course", async () => {
    setup(
      analytics({
        enrolled_students: 3,
        enough_students: false,
        live_hours: null,
        notes_read: null,
        flashcard_reviews: null,
        decks_completed: null,
        weeks: [],
      }),
    );

    expect(
      await screen.findByText(/at least 5 students are enrolled \(3 now\)/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("figure")).not.toBeInTheDocument();
  });
});
