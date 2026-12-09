"use client";

import type {
  AnalyticsDashboard,
  CourseAnalytics,
  MyActivity,
} from "@lecture-assistant/api-client";
import { useQuery } from "@tanstack/react-query";

import { useAuth } from "@/lib/auth/session";
import { unwrap } from "@/lib/courses";

export const RANGES = [7, 30, 90, 365] as const;
export type RangeDays = (typeof RANGES)[number];

/** Admin dashboard figures for the last `days` days, from the nightly/hourly rollups. */
export function useDashboard(days: RangeDays) {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["admin", "analytics", days],
    queryFn: async (): Promise<AnalyticsDashboard> =>
      unwrap(client.GET("/api/v1/admin/analytics/dashboard", { params: { query: { days } } })),
  });
}

export function useMyActivity() {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["me", "activity"],
    queryFn: async (): Promise<MyActivity> => unwrap(client.GET("/api/v1/me/activity")),
  });
}

/** Course figures for its teachers (groups under five withheld, ADR 0029). */
export function useCourseAnalytics(courseId: string, days: RangeDays) {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["courses", courseId, "analytics", days],
    queryFn: async (): Promise<CourseAnalytics> =>
      unwrap(
        client.GET("/api/v1/courses/{course_id}/analytics", {
          params: { path: { course_id: courseId }, query: { days } },
        }),
      ),
  });
}
