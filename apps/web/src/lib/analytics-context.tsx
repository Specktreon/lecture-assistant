"use client";

import { createContext, useContext, useEffect, useState } from "react";

import { createAnalytics, type Analytics } from "@/lib/analytics";
import { useAuth } from "@/lib/auth/session";
import { env } from "@/lib/env";

const AnalyticsContext = createContext<Analytics | null>(null);

/** One analytics queue per tab, sending with the signed-in user's token. */
export function AnalyticsProvider({ children }: { children: React.ReactNode }) {
  const { client, store } = useAuth();
  const [analytics] = useState(() =>
    createAnalytics({
      client,
      beaconUrl: `${env.apiBaseUrl}/api/v1/events/beacon`,
      getToken: () => store.get()?.accessToken ?? null,
    }),
  );
  useEffect(() => analytics.start(), [analytics]);
  return <AnalyticsContext.Provider value={analytics}>{children}</AnalyticsContext.Provider>;
}

export function useAnalytics(): Analytics {
  const value = useContext(AnalyticsContext);
  if (!value) throw new Error("useAnalytics must be used inside <AnalyticsProvider>");
  return value;
}

/** The analytics queue, or null outside a provider (unit tests render without one). */
export function useOptionalAnalytics(): Analytics | null {
  return useContext(AnalyticsContext);
}
