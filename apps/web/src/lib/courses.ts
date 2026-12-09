"use client";

import type { CourseOut, CourseStatus, LectureOut } from "@lecture-assistant/api-client";
import { type QueryClient, useQuery } from "@tanstack/react-query";

import { useAuth } from "@/lib/auth/session";

/** Error thrown by query functions: keeps the problem body and the HTTP status. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly problem: unknown,
  ) {
    super(`API ${status}`);
  }
}

export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

export async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await call;
  if (data === undefined) throw new ApiError(response.status, error);
  return data;
}

/** Reload course lists after a change. A first load still in flight may have started
 * before the change, and invalidating would reuse it: cancel it, then fetch again. */
export async function refreshCourses(queryClient: QueryClient): Promise<void> {
  await queryClient.cancelQueries({ queryKey: ["courses"] });
  await queryClient.invalidateQueries({ queryKey: ["courses"] });
}

/** Courses I teach or attend; every course for admins. */
export function useCourses(status: CourseStatus = "active") {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["courses", "list", status],
    queryFn: () => unwrap(client.GET("/api/v1/courses", { params: { query: { status } } })),
  });
}

export function useCourse(courseId: string) {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["courses", courseId],
    queryFn: () =>
      unwrap(
        client.GET("/api/v1/courses/{course_id}", { params: { path: { course_id: courseId } } }),
      ),
  });
}

export function useLectures(courseId: string, includeArchived = false) {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["courses", courseId, "lectures", includeArchived],
    queryFn: () =>
      unwrap(
        client.GET("/api/v1/courses/{course_id}/lectures", {
          params: { path: { course_id: courseId }, query: { include_archived: includeArchived } },
        }),
      ),
  });
}

export function useRoster(courseId: string, enabled: boolean) {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["courses", courseId, "students"],
    enabled,
    queryFn: () =>
      unwrap(
        client.GET("/api/v1/courses/{course_id}/students", {
          params: { path: { course_id: courseId } },
        }),
      ),
  });
}

export function useLecture(lectureId: string) {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["lectures", lectureId],
    queryFn: () =>
      unwrap(
        client.GET("/api/v1/lectures/{lecture_id}", {
          params: { path: { lecture_id: lectureId } },
        }),
      ),
  });
}

export function useLectureByToken(token: string) {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["lectures", "by-token", token],
    queryFn: () =>
      unwrap(client.GET("/api/v1/lectures/by-token/{token}", { params: { path: { token } } })),
  });
}

// --- Pure helpers (tested) -------------------------------------------------------------

/** Monday 00:00 (local time) of the week containing `date`. */
export function weekStart(date: Date): Date {
  const start = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const offset = (start.getDay() + 6) % 7; // Monday = 0
  start.setDate(start.getDate() - offset);
  return start;
}

export interface LectureWeek {
  start: Date;
  lectures: LectureOut[];
}

/** Lectures grouped by calendar week, weeks and lectures in time order. */
export function groupByWeek(lectures: readonly LectureOut[]): LectureWeek[] {
  const sorted = [...lectures].sort(
    (a, b) => Date.parse(a.scheduled_start) - Date.parse(b.scheduled_start),
  );
  const weeks = new Map<number, LectureWeek>();
  for (const lecture of sorted) {
    const start = weekStart(new Date(lecture.scheduled_start));
    const key = start.getTime();
    const week = weeks.get(key) ?? { start, lectures: [] };
    week.lectures.push(lecture);
    weeks.set(key, week);
  }
  return [...weeks.values()];
}

export type LectureTiming = "upcoming" | "past" | "archived";

/** Upcoming and past are derived from the schedule; only `archived` is stored (ADR 0015). */
export function lectureTiming(lecture: LectureOut, now: Date = new Date()): LectureTiming {
  if (lecture.status === "archived") return "archived";
  const end = lecture.scheduled_end ?? lecture.scheduled_start;
  return Date.parse(end) < now.getTime() ? "past" : "upcoming";
}

/** Value for <input type="datetime-local"> in the browser's time zone. */
export function toLocalInput(iso: string): string {
  const date = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}`
  );
}

/** ISO string (with offset) from a datetime-local value; null when empty or invalid. */
export function fromLocalInput(value: string): string | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

/** `ABCD-EFGH`: easier to read aloud and copy from a slide. */
export function formatJoinCode(code: string): string {
  return code.length === 8 ? `${code.slice(0, 4)}-${code.slice(4)}` : code;
}

/** Next scheduled lecture across courses, soonest first. */
export function upcomingLectures(courses: readonly CourseOut[]) {
  return courses
    .flatMap((course) => (course.next_lecture ? [{ course, lecture: course.next_lecture }] : []))
    .sort((a, b) => Date.parse(a.lecture.scheduled_start) - Date.parse(b.lecture.scheduled_start));
}
