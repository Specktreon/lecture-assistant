import type { CourseOut, LectureOut } from "@lecture-assistant/api-client";

export const COURSE_ID = "00000000-0000-4000-8000-00000000c001";
export const LECTURE_ID = "00000000-0000-4000-8000-00000000a001";

export function course(overrides: Partial<CourseOut> = {}): CourseOut {
  return {
    id: COURSE_ID,
    title: "Algèbre linéaire",
    code: "MATH101",
    description: "",
    status: "active",
    teachers: [{ id: "t1", full_name: "Tina Teacher", role: "owner" }],
    next_lecture: null,
    viewer: { is_teacher: false, is_enrolled: true, can_manage: false, is_admin: false },
    join_code: null,
    join_enabled: null,
    student_count: null,
    created_at: "2026-12-01T10:00:00Z",
    ...overrides,
  };
}

export const STAFF_VIEW = {
  viewer: { is_teacher: true, is_enrolled: false, can_manage: true, is_admin: false },
  join_code: "ABCD2345",
  join_enabled: true,
  student_count: 1,
} satisfies Partial<CourseOut>;

export function lecture(overrides: Partial<LectureOut> = {}): LectureOut {
  return {
    id: LECTURE_ID,
    course_id: COURSE_ID,
    course_title: "Algèbre linéaire",
    title: "Vector spaces",
    description: "",
    scheduled_start: "2030-01-07T09:00:00Z",
    scheduled_end: null,
    source_language: "fr",
    status: "scheduled",
    viewer: { can_manage: false },
    invite_token: null,
    created_at: "2026-12-01T10:00:00Z",
    ...overrides,
  };
}
