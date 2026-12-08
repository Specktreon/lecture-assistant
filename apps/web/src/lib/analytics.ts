/**
 * Tiny analytics client (~2 kB). Queues events, sends them in batches of up to 50 every
 * 10 s through the API client, and on page hide hands what is left to
 * `navigator.sendBeacon` (POST /api/v1/events/beacon; the token travels in a text/plain
 * body because beacons cannot set headers). Properties must match the server's schema
 * for the event; the server drops anything else. Never put free text in properties.
 */
import type { ApiClient, EventIn } from "@lecture-assistant/api-client";

export type EventProps = Record<string, string | number | boolean>;

export interface AnalyticsOptions {
  client: ApiClient;
  beaconUrl: string;
  getToken: () => string | null;
  appVersion?: string;
  sendBeacon?: (url: string, data: Blob) => boolean;
  intervalMs?: number;
}

const MAX_BATCH = 50;
const MAX_QUEUE = 500;

export function createAnalytics(options: AnalyticsOptions) {
  const { client, beaconUrl, getToken } = options;
  const beacon = options.sendBeacon ?? ((url, data) => navigator.sendBeacon(url, data));
  let queue: EventIn[] = [];
  let inFlight: Promise<void> | null = null;

  function forget(batch: EventIn[]) {
    const sent = new Set(batch.map((event) => event.event_id));
    queue = queue.filter((event) => !sent.has(event.event_id));
  }

  function track(
    name: string,
    properties: EventProps = {},
    context: { course_id?: string; lecture_id?: string } = {},
  ) {
    if (queue.length >= MAX_QUEUE) queue.shift();
    queue.push({
      event_id: crypto.randomUUID(),
      event_name: name,
      occurred_at: new Date().toISOString(),
      properties,
      ...context,
      client: { surface: "web", app_version: options.appVersion ?? null, ua_family: null },
    });
    if (queue.length >= MAX_BATCH) void flush();
  }

  async function send() {
    while (queue.length > 0 && getToken()) {
      const batch = queue.slice(0, MAX_BATCH);
      const { response } = await client.POST("/api/v1/events", { body: { events: batch } });
      if (!response.ok && response.status !== 422) return; // keep them for the next try
      // A beacon may have drained this batch while the request was in flight.
      // Remove only acknowledged IDs, preserving events queued in the meantime.
      forget(batch);
    }
  }

  /** One send at a time, so concurrent calls never post the same events twice. */
  function flush(): Promise<void> {
    inFlight ??= send()
      .catch(() => undefined) // offline: keep the queue for the next tick
      .finally(() => {
        inFlight = null;
      });
    return inFlight;
  }

  function flushWithBeacon() {
    const token = getToken();
    while (queue.length > 0 && token) {
      const batch = queue.slice(0, MAX_BATCH);
      const body = JSON.stringify({ access_token: token, events: batch });
      if (!beacon(beaconUrl, new Blob([body], { type: "text/plain" }))) return;
      forget(batch);
    }
  }

  function start(): () => void {
    const timer = setInterval(() => void flush(), options.intervalMs ?? 10_000);
    const onHide = () => {
      if (document.visibilityState === "hidden") flushWithBeacon();
    };
    document.addEventListener("visibilitychange", onHide);
    window.addEventListener("pagehide", flushWithBeacon);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onHide);
      window.removeEventListener("pagehide", flushWithBeacon);
    };
  }

  return { track, flush, flushWithBeacon, start, pending: () => queue.length };
}

export type Analytics = ReturnType<typeof createAnalytics>;
