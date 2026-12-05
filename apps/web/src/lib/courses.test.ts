import { describe, expect, it } from "vitest";

import { lecture } from "@/test/course-fixtures";

import {
  formatJoinCode,
  fromLocalInput,
  groupByWeek,
  lectureTiming,
  toLocalInput,
  upcomingLectures,
  weekStart,
} from "./courses";
import { course } from "@/test/course-fixtures";

describe("weekStart", () => {
  it("returns the Monday of the week", () => {
    const sunday = new Date(2030, 0, 13, 12);
    const monday = new Date(2030, 0, 7, 12);
    expect(weekStart(sunday)).toEqual(new Date(2030, 0, 7));
    expect(weekStart(monday)).toEqual(new Date(2030, 0, 7));
  });
});

describe("groupByWeek", () => {
  it("groups by calendar week in time order", () => {
    const at = (d: number) => new Date(2030, 0, d, 12).toISOString();
    const items = [
      lecture({ id: "c", scheduled_start: at(15) }),
      lecture({ id: "a", scheduled_start: at(7) }),
      lecture({ id: "b", scheduled_start: at(10) }),
    ];
    const weeks = groupByWeek(items);
    expect(weeks.map((w) => w.lectures.map((l) => l.id))).toEqual([["a", "b"], ["c"]]);
    expect(weeks[1]?.start).toEqual(new Date(2030, 0, 14));
  });
});

describe("lectureTiming", () => {
  const now = new Date("2030-01-07T10:00:00Z");
  it("derives upcoming and past from the schedule", () => {
    expect(lectureTiming(lecture({ scheduled_start: "2030-01-08T09:00:00Z" }), now)).toBe(
      "upcoming",
    );
    expect(lectureTiming(lecture({ scheduled_start: "2030-01-06T09:00:00Z" }), now)).toBe("past");
    // Still running: not past until it ends.
    expect(
      lectureTiming(
        lecture({ scheduled_start: "2030-01-07T09:00:00Z", scheduled_end: "2030-01-07T11:00:00Z" }),
        now,
      ),
    ).toBe("upcoming");
    expect(lectureTiming(lecture({ status: "archived" }), now)).toBe("archived");
  });
});

describe("datetime-local conversion", () => {
  it("round-trips through the local time zone", () => {
    const iso = new Date(2030, 0, 7, 9, 30).toISOString();
    expect(toLocalInput(iso)).toBe("2030-01-07T09:30");
    expect(fromLocalInput("2030-01-07T09:30")).toBe(iso);
    expect(fromLocalInput("")).toBeNull();
    expect(fromLocalInput("nope")).toBeNull();
  });
});

describe("formatJoinCode", () => {
  it("splits eight-character codes", () => {
    expect(formatJoinCode("ABCD2345")).toBe("ABCD-2345");
    expect(formatJoinCode("ABC")).toBe("ABC");
  });
});

describe("upcomingLectures", () => {
  it("lists next lectures soonest first", () => {
    const next = (id: string, start: string) => ({ id, title: id, scheduled_start: start });
    const result = upcomingLectures([
      course({ id: "1", next_lecture: next("later", "2030-02-01T09:00:00Z") }),
      course({ id: "2", next_lecture: null }),
      course({ id: "3", next_lecture: next("sooner", "2030-01-01T09:00:00Z") }),
    ]);
    expect(result.map((r) => r.lecture.id)).toEqual(["sooner", "later"]);
  });
});
