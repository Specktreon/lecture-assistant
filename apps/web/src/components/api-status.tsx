"use client";

import type { ApiClient } from "@lecture-assistant/api-client";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

export function ApiStatus({ client = api }: { client?: ApiClient }) {
  const t = useTranslations("apiStatus");
  const health = useQuery({
    queryKey: ["health"],
    queryFn: async () => {
      const { data, error } = await client.GET("/healthz");
      if (error !== undefined || !data) throw new Error("Health check failed");
      return data;
    },
    refetchInterval: 30_000,
  });

  const state = health.isPending ? "checking" : health.isError ? "offline" : "online";

  return (
    <p
      role="status"
      aria-label={t("label")}
      className="flex items-center gap-2 text-sm text-muted-foreground"
    >
      <span
        aria-hidden="true"
        className={cn(
          "size-2 rounded-full",
          state === "online" && "bg-status-approved",
          state === "offline" && "bg-status-live",
          state === "checking" && "bg-muted-foreground",
        )}
      />
      {t(state)}
    </p>
  );
}
