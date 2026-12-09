"use client";

import type { AnalyticsDashboard, MyActivity } from "@lecture-assistant/api-client";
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
