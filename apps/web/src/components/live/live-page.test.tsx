import type { LiveState } from "@lecture-assistant/api-client";
import { focusManager } from "@tanstack/react-query";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AnalyticsProvider } from "@/lib/analytics-context";
import { createMemoryStore } from "@/lib/auth/token-store";
import type { LiveTransport } from "@/lib/live/reader";
import { LECTURE_ID, lecture } from "@/test/course-fixtures";
import { fakeApi, problem } from "@/test/fake-api";
import { liveSegment, liveSession, RECORDING_ID } from "@/test/live-fixtures";
import { renderWithProviders } from "@/test/render";
import { LiveLecturePage } from "./live-page";

afterEach(() => {
  window.localStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  focusManager.setFocused(undefined);
});
function setup(accessToken = "first-token") {
  const connections: Array<{
    controller: ReadableStreamDefaultController<Uint8Array>;
    signal: AbortSignal;
    cancelled: ReturnType<typeof vi.fn>;
  }> = [];
  const transport: LiveTransport = {
    open: vi.fn(async (_cursor, signal) => {
      const cancelled = vi.fn();
      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          connections.push({ controller, signal, cancelled });
        },
        cancel: cancelled,
      });
      return {
        stream,
        response: new Response(null, { headers: { "content-type": "text/event-stream" } }),
      };
    }),
    snapshot: vi.fn(async (): Promise<LiveState> => ({ session: liveSession(), segments: [] })),
  };
  const api = fakeApi({
    [`GET /api/v1/lectures/${LECTURE_ID}`]: () => ({ body: lecture() }),
    "GET /api/v1/languages": () => ({
      body: {
        items: [
          {
            code: "fr",
            name: "French",
            native_name: "Français",
            rtl: false,
            enabled_for_live: true,
          },
          { code: "ar", name: "Arabic", native_name: "العربية", rtl: true, enabled_for_live: true },
          {
            code: "de",
            name: "German",
            native_name: "Deutsch",
            rtl: false,
            enabled_for_live: false,
          },
        ],
      },
    }),
    "POST /api/v1/events": () => ({ status: 202, body: { accepted: 1, dropped: 0 } }),
  });
  const store = createMemoryStore({
    accessToken,
    refreshToken: "r",
    expiresAt: Date.now() + 3_600_000,
  });
  const app = renderWithProviders(
    <AnalyticsProvider>
      <LiveLecturePage lectureId={LECTURE_ID} transport={transport} />
    </AnalyticsProvider>,
    { auth: { store, client: api.client } },
  );
  const emit = async (event: string, data: unknown, id = "1-0") =>
    act(async () => {
      connections[connections.length - 1]!.controller.enqueue(
        new TextEncoder().encode(`id: ${id}\nevent: ${event}\ndata: ${JSON.stringify(data)}\n\n`),
      );
    });
  return { ...app, api, store, transport, connections, emit };
}
const connected = () => screen.findByText("Connected to the live lecture.");
const jwt = (sub: string, version: number) =>
  `header.${btoa(JSON.stringify({ sub, version }))}.signature`;

describe("live lecture view", () => {
  it("shows original-language unreviewed content, source states, stable finals and replaceable partials", async () => {
    const app = setup();
    await connected();
    await app.emit("snapshot", { session: null, segments: [], source_status: null });
    expect(screen.getByText("Waiting for the teacher to start recording.")).toBeInTheDocument();
    await app.emit("snapshot", { session: liveSession(), segments: [] });
    expect(screen.getByText("Live — unreviewed")).toBeInTheDocument();
    expect(screen.getByText("Spoken language: Français. Original transcript.")).toBeInTheDocument();
    expect(screen.getByText(/Demo transcript:/)).toBeInTheDocument();
    await app.emit("segment.partial", {
      session_id: RECORDING_ID,
      pid: "p",
      start_ms: 0,
      text: "Un espace",
    });
    expect(screen.getByLabelText("Speech being recognized")).toHaveTextContent("Un espace");
    await app.emit("segment.final", liveSegment(0));
    await app.emit("segment.final", liveSegment(0));
    const region = screen.getByRole("region", { name: "Live transcript" });
    expect(within(region).getAllByRole("listitem")).toHaveLength(1);
    expect(screen.queryByLabelText("Speech being recognized")).not.toBeInTheDocument();
    await app.emit("status", { session_id: RECORDING_ID, status: "reconnecting_source" });
    await app.emit("segment.final", liveSegment(1));
    expect(
      screen.getByText("The recording source is reconnecting. Audio may be delayed."),
    ).toBeInTheDocument();
    expect(screen.getByText("Connected to the live lecture.")).toBeInTheDocument();
    await app.emit("status", { session_id: RECORDING_ID, status: "paused" });
    expect(screen.getByText("The teacher paused recording.")).toBeInTheDocument();
    await app.emit("status", { session_id: RECORDING_ID, status: "ended" });
    await app.emit("segment.final", liveSegment(2));
    expect(screen.getByText("The recording has ended.")).toBeInTheDocument();
    expect(within(region).getAllByRole("listitem")).toHaveLength(3);
  });

  it("preserves reading position until Jump to live and exposes text/spacing controls", async () => {
    const app = setup();
    await connected();
    await app.emit("snapshot", { session: liveSession(), segments: [liveSegment(0)] });
    const region = screen.getByRole("region", { name: "Live transcript" });
    Object.defineProperties(region, {
      scrollHeight: { configurable: true, value: 1000 },
      clientHeight: { configurable: true, value: 200 },
    });
    region.scrollTop = 100;
    fireEvent.scroll(region);
    await app.emit("segment.final", liveSegment(1));
    expect(region.scrollTop).toBe(100);
    await userEvent.selectOptions(screen.getByLabelText("Font size"), "largest");
    await userEvent.selectOptions(screen.getByLabelText("Line spacing"), "wide");
    expect(region).toHaveClass("text-2xl", "leading-loose");
    await userEvent.click(screen.getByRole("button", { name: "Jump to live" }));
    expect(region.scrollTop).toBe(1000);
    expect(screen.queryByRole("button", { name: "Jump to live" })).not.toBeInTheDocument();
    expect(screen.getByText(/Timestamps show time within each recording/)).toBeInTheDocument();
  });

  it("aborts the old identity's stream and clears its transcript when account tokens change", async () => {
    const app = setup();
    await connected();
    await app.emit("snapshot", {
      session: liveSession(),
      segments: [liveSegment(0, { text: "Previous account lecture." })],
    });
    expect(screen.getByText("Previous account lecture.")).toBeInTheDocument();
    act(() =>
      app.store.set({
        accessToken: "second-token",
        refreshToken: "other",
        expiresAt: Date.now() + 3_600_000,
      }),
    );
    await waitFor(() => expect(app.connections).toHaveLength(2));
    expect(app.connections[0]?.signal.aborted).toBe(true);
    expect(app.connections[0]?.cancelled).toHaveBeenCalledOnce();
    expect(screen.queryByText("Previous account lecture.")).not.toBeInTheDocument();
    await app.emit("snapshot", { session: null, segments: [] });
    expect(screen.getByText("Waiting for the teacher to start recording.")).toBeInTheDocument();
  });

  it("preserves stream, scrollback and reading settings across same-account JWT refresh, then clears on a different subject", async () => {
    const app = setup(jwt("student-one", 1));
    await connected();
    await app.emit("snapshot", {
      session: liveSession(),
      segments: [liveSegment(0, { text: "Earlier lecture explanation." })],
    });
    const region = screen.getByRole("region", { name: "Live transcript" });
    Object.defineProperties(region, {
      scrollHeight: { configurable: true, value: 1000 },
      clientHeight: { configurable: true, value: 200 },
    });
    region.scrollTop = 100;
    fireEvent.scroll(region);
    await userEvent.selectOptions(screen.getByLabelText("Font size"), "largest");
    await userEvent.selectOptions(screen.getByLabelText("Line spacing"), "wide");
    act(() =>
      app.store.set({
        accessToken: jwt("student-one", 2),
        refreshToken: "rotated",
        expiresAt: Date.now() + 3_600_000,
      }),
    );
    expect(app.transport.open).toHaveBeenCalledOnce();
    expect(app.connections[0]?.signal.aborted).toBe(false);
    expect(screen.getByRole("region", { name: "Live transcript" })).toBe(region);
    expect(region).toHaveTextContent("Earlier lecture explanation.");
    expect(region.scrollTop).toBe(100);
    expect(region).toHaveClass("text-2xl", "leading-loose");
    expect(screen.getByRole("button", { name: "Jump to live" })).toBeInTheDocument();
    await app.emit("segment.final", liveSegment(1));
    expect(region).toHaveTextContent("Sentence 1.");
    expect(region.scrollTop).toBe(100);
    act(() =>
      app.store.set({
        accessToken: jwt("student-two", 1),
        refreshToken: "different",
        expiresAt: Date.now() + 3_600_000,
      }),
    );
    await waitFor(() => expect(app.transport.open).toHaveBeenCalledTimes(2));
    expect(app.connections[0]?.signal.aborted).toBe(true);
    expect(app.connections[0]?.cancelled).toHaveBeenCalledOnce();
    expect(screen.queryByText("Earlier lecture explanation.")).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Live transcript" })).not.toBe(region);
    expect(screen.getByLabelText("Font size")).toHaveValue("large");
  });

  it("keeps the active stream mounted through cached lecture refetch failures", async () => {
    const app = setup();
    await connected();
    await app.emit("snapshot", { session: liveSession(), segments: [liveSegment(0)] });
    const fail = vi.fn(() => problem("service-unavailable", 503));
    app.api.routes[`GET /api/v1/lectures/${LECTURE_ID}`] = fail;
    focusManager.setFocused(false);
    await act(async () => focusManager.setFocused(true));
    await waitFor(() => expect(fail).toHaveBeenCalled());
    await app.emit("segment.final", liveSegment(1));
    expect(screen.getByText("Sentence 1.")).toBeInTheDocument();
    expect(app.transport.open).toHaveBeenCalledOnce();
    expect(app.connections[0]?.signal.aborted).toBe(false);
  });

  it("hides cached content and stops the viewer when enrollment access is denied", async () => {
    const app = setup();
    await connected();
    await app.emit("snapshot", {
      session: liveSession(),
      segments: [liveSegment(0, { text: "Private lecture content." })],
    });
    vi.mocked(app.transport.open).mockResolvedValue({
      response: new Response(null, { status: 403 }),
    });
    act(() => app.connections[0]!.controller.close());
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Access to this live lecture is no longer available.",
    );
    expect(screen.queryByText("Private lecture content.")).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Live transcript" })).not.toBeInTheDocument();
    expect(app.connections[0]?.signal.aborted).toBe(true);
  });

  it("announces only finals at most once in five seconds", async () => {
    vi.useFakeTimers();
    const app = setup();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    await app.emit("snapshot", { session: liveSession(), segments: [] });
    await app.emit("segment.partial", {
      session_id: RECORDING_ID,
      pid: "p",
      start_ms: 0,
      text: "Partial words",
    });
    const announcement = screen.getByTestId("live-announcement");
    expect(announcement).toBeEmptyDOMElement();
    await app.emit("segment.final", liveSegment(0));
    await app.emit("segment.final", liveSegment(1));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(4999);
    });
    expect(announcement).toBeEmptyDOMElement();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(announcement).toHaveTextContent("Sentence 0. Sentence 1.");
    await app.emit("segment.final", liveSegment(2));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(4999);
    });
    expect(announcement).toHaveTextContent("Sentence 0. Sentence 1.");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(announcement).toHaveTextContent("Sentence 2.");
    app.unmount();
  });

  it("tracks only visible watch seconds and emits metadata-only joined/left events", async () => {
    vi.useFakeTimers();
    let clock = 0;
    vi.spyOn(performance, "now").mockImplementation(() => clock);
    const visibility = vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
    const beacon = vi.fn<(url: string, data: Blob) => boolean>(() => true);
    vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { sendBeacon: beacon }));
    const app = setup();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    await app.emit("snapshot", { session: liveSession(), segments: [liveSegment(0)] });
    clock = 20000;
    visibility.mockReturnValue("hidden");
    fireEvent(document, new Event("visibilitychange"));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(70000);
    });
    const posted = app.api.calls
      .filter((call) => call.path === "/api/v1/events")
      .flatMap(
        (call) =>
          (
            call.body as {
              events: Array<{ event_name: string; properties: Record<string, unknown> }>;
            }
          ).events,
      );
    expect(
      posted
        .filter((event) => event.event_name === "live.heartbeat")
        .map((event) => event.properties.visible_s),
    ).toEqual([20]);
    clock = 220000;
    visibility.mockReturnValue("visible");
    fireEvent(document, new Event("visibilitychange"));
    clock = 235000;
    fireEvent(window, new Event("pagehide"));
    const beacons = (
      await Promise.all(
        beacon.mock.calls.map(
          async ([, blob]) =>
            JSON.parse(await blob.text()) as {
              events: Array<{ event_name: string; properties: Record<string, unknown> }>;
            },
        ),
      )
    ).flatMap((body) => body.events);
    expect(
      beacons.some(
        (event) => event.event_name === "live.heartbeat" && event.properties.visible_s === 15,
      ),
    ).toBe(true);
    expect(beacons.some((event) => event.event_name === "live.left")).toBe(true);
    expect(
      [...posted, ...beacons].filter((event) => event.event_name === "live.joined"),
    ).toHaveLength(1);
    expect(JSON.stringify([...posted, ...beacons])).not.toContain("Sentence 0.");
    app.unmount();
  });

  it("stops activity heartbeats after access is revoked", async () => {
    vi.useFakeTimers();
    let clock = 0;
    vi.spyOn(performance, "now").mockImplementation(() => clock);
    const app = setup();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    await app.emit("snapshot", { session: liveSession(), segments: [liveSegment(0)] });
    vi.mocked(app.transport.open).mockResolvedValue({
      response: new Response(null, { status: 403 }),
    });
    act(() => app.connections[0]!.controller.close());
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
    });
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Access to this live lecture is no longer available.",
    );
    clock = 120000;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(120000);
    });
    const events = app.api.calls
      .filter((call) => call.path === "/api/v1/events")
      .flatMap((call) => (call.body as { events: Array<{ event_name: string }> }).events);
    expect(events.some((event) => event.event_name === "live.left")).toBe(true);
    expect(events.some((event) => event.event_name === "live.heartbeat")).toBe(false);
    app.unmount();
  });

  it("reads translations interlinear in the chosen language, right to left for Arabic", async () => {
    const user = userEvent.setup();
    const app = setup();
    await connected();
    const picker = screen.getByLabelText("Read in");
    expect(
      within(picker)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["Original (Français)", "العربية"]);
    await user.selectOptions(picker, "ar");
    await waitFor(() => expect(app.connections).toHaveLength(2));
    expect(vi.mocked(app.transport.open).mock.calls.at(-1)?.[2]).toBe("ar");
    expect(window.localStorage.getItem("lecture-assistant.reading-language")).toBe("ar");
    await connected();
    await app.emit("snapshot", {
      session: liveSession(),
      segments: [liveSegment(0), liveSegment(1), liveSegment(2)],
      translations: [{ seq_from: 0, seq_to: 1, lang: "ar", text: "الجملة الأولى." }],
    });
    const translated = await screen.findByText("الجملة الأولى.");
    expect(translated).toHaveAttribute("dir", "rtl");
    expect(translated).toHaveAttribute("lang", "ar");
    expect(screen.getByText("Sentence 0. Sentence 1.")).toHaveAttribute("lang", "fr");
    expect(screen.getByText("Sentence 2.")).toBeInTheDocument();

    await app.emit("translation.failed", { seq_from: 2, seq_to: 2, lang: "ar" }, "2-0");
    expect(screen.getByText("Translation unavailable for this sentence.")).toBeInTheDocument();
    await app.emit("translation", { seq_from: 2, seq_to: 2, lang: "ar", text: "الثانية." }, "3-0");
    expect(screen.getByText("الثانية.")).toBeInTheDocument();
    expect(screen.queryByText("Translation unavailable for this sentence.")).toBeNull();

    await user.click(screen.getByLabelText("Hide the original"));
    expect(screen.queryByText("Sentence 0. Sentence 1.")).toBeNull();
    expect(screen.getByText("الجملة الأولى.")).toBeInTheDocument();
    app.unmount();
  });
});
