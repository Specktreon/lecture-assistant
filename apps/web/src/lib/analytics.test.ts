import { describe, expect, it, vi } from "vitest";

import { fakeApi } from "@/test/fake-api";

import { createAnalytics } from "./analytics";

function setup(token: string | null = "tok") {
  const api = fakeApi({ "POST /api/v1/events": () => ({ body: { accepted: 1, dropped: 0 } }) });
  const beacon = vi.fn<(url: string, data: Blob) => boolean>(() => true);
  const analytics = createAnalytics({
    client: api.client,
    beaconUrl: "http://api.test/api/v1/events/beacon",
    getToken: () => token,
    sendBeacon: beacon,
  });
  return { api, beacon, analytics };
}

describe("analytics SDK", () => {
  it("batches events and sends them on flush", async () => {
    const { api, analytics } = setup();
    analytics.track("notes.opened", {}, { lecture_id: "l1" });
    analytics.track("summary.viewed");
    await analytics.flush();
    expect(api.calls).toHaveLength(1);
    const body = api.calls[0]?.body as { events: { event_name: string; lecture_id?: string }[] };
    expect(body.events.map((e) => e.event_name)).toEqual(["notes.opened", "summary.viewed"]);
    expect(body.events[0]?.lecture_id).toBe("l1");
    expect(analytics.pending()).toBe(0);
  });

  it("splits into batches of 50", async () => {
    const { api, analytics } = setup();
    for (let i = 0; i < 120; i += 1) analytics.track("transcript.viewed");
    await analytics.flush();
    const sizes = api.calls.map((c) => (c.body as { events: unknown[] }).events.length);
    expect(sizes.reduce((a, b) => a + b, 0)).toBe(120);
    expect(Math.max(...sizes)).toBeLessThanOrEqual(50);
  });

  it("keeps events while signed out", async () => {
    const { api, analytics } = setup(null);
    analytics.track("notes.opened");
    await analytics.flush();
    expect(api.calls).toHaveLength(0);
    expect(analytics.pending()).toBe(1);
  });

  it("hands the rest to sendBeacon with the token in a text body", async () => {
    const { beacon, analytics } = setup();
    analytics.track("notes.opened");
    analytics.flushWithBeacon();
    expect(beacon).toHaveBeenCalledOnce();
    const blob = beacon.mock.calls[0]?.[1] as Blob;
    expect(blob.type).toBe("text/plain");
    const sent = JSON.parse(await blob.text()) as { access_token: string; events: unknown[] };
    expect(sent.access_token).toBe("tok");
    expect(sent.events).toHaveLength(1);
    expect(analytics.pending()).toBe(0);
  });
});
