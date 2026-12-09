"use client";

import { useEffect, useRef } from "react";

import type { EventProps } from "@/lib/analytics";
import { useOptionalAnalytics } from "@/lib/analytics-context";

export interface TrackContext {
  course_id?: string;
  lecture_id?: string;
}

/** A `track` function that does nothing outside an analytics provider. */
export function useTrack() {
  const analytics = useOptionalAnalytics();
  return (name: string, properties: EventProps = {}, context: TrackContext = {}) =>
    analytics?.track(name, properties, context);
}

/** Send `name` once per mount, as soon as `ready` (e.g. the page's data loaded). */
export function useTrackOnce(
  name: string,
  context: TrackContext,
  ready = true,
  properties: EventProps = {},
) {
  const analytics = useOptionalAnalytics();
  const sent = useRef(false);
  const { course_id, lecture_id } = context;
  const props = JSON.stringify(properties);
  useEffect(() => {
    if (!ready || sent.current || !analytics) return;
    sent.current = true;
    analytics.track(name, JSON.parse(props) as EventProps, { course_id, lecture_id });
  }, [analytics, name, ready, course_id, lecture_id, props]);
}

function scrollPercent(): number {
  const root = document.documentElement;
  const scrollable = root.scrollHeight - window.innerHeight;
  if (scrollable <= 0) return 100;
  return Math.round(Math.min(100, Math.max(0, (window.scrollY / scrollable) * 100)));
}

/** `notes.read`: seconds the notes were on screen (tab visible) and how far the reader
 * scrolled. Sent once when the notes are left, hidden or the page closes. */
export function useReadingTime(context: TrackContext, enabled: boolean) {
  const analytics = useOptionalAnalytics();
  const { course_id, lecture_id } = context;
  useEffect(() => {
    if (!enabled || !analytics) return;
    let visibleFrom: number | null =
      document.visibilityState === "visible" ? performance.now() : null;
    let visibleMs = 0;
    let deepest = scrollPercent();
    let sent = false;
    const collect = () => {
      const now = performance.now();
      if (visibleFrom !== null) visibleMs += now - visibleFrom;
      visibleFrom = document.visibilityState === "visible" ? now : null;
    };
    const onScroll = () => {
      deepest = Math.max(deepest, scrollPercent());
    };
    const send = () => {
      if (sent) return;
      collect();
      const seconds = Math.min(86_400, Math.round(visibleMs / 1000));
      if (seconds <= 0) return;
      sent = true;
      analytics.track("notes.read", { seconds, scroll_pct: deepest }, { course_id, lecture_id });
    };
    const hide = () => {
      send();
      analytics.flushWithBeacon();
    };
    document.addEventListener("visibilitychange", collect);
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("pagehide", hide);
    return () => {
      send();
      document.removeEventListener("visibilitychange", collect);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("pagehide", hide);
    };
  }, [analytics, enabled, course_id, lecture_id]);
}
