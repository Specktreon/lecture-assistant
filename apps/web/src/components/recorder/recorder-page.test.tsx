import {
  createApiClient,
  type RecorderTicket,
  type RecordingSessionOut,
} from "@lecture-assistant/api-client";
import { focusManager } from "@tanstack/react-query";
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { createMemoryStore } from "@/lib/auth/token-store";
import { RecorderConnection, type ServerMessage, type SocketLike } from "@/lib/recorder/connection";
import { MemoryFrameStore } from "@/lib/recorder/frame-store";
import { LECTURE_ID, lecture } from "@/test/course-fixtures";
import { fakeApi, problem } from "@/test/fake-api";
import { renderWithProviders } from "@/test/render";

import { RecorderPage } from "./recorder-page";
import type { RecorderRuntime } from "./runtime";

const SESSION_ID = "00000000-0000-4000-8000-000000000022";
const session: RecordingSessionOut = {
  id: SESSION_ID,
  lecture_id: LECTURE_ID,
  status: "live",
  started_at: "2026-12-08T09:00:00Z",
  ended_at: null,
  duration_ms: null,
  last_seq: -1,
  gaps: [],
  asr_provider: "replay",
  language: "fr",
};
const ticket: RecorderTicket = {
  session,
  ticket: "single-use",
  ingest_url: "ws://ingest.test",
  expires_at: "2030-01-01T00:00:00Z",
};

class Socket implements SocketLike {
  binaryType = "arraybuffer";
  readyState = 1;
  onopen: SocketLike["onopen"] = null;
  onmessage: SocketLike["onmessage"] = null;
  onclose: SocketLike["onclose"] = null;
  onerror: SocketLike["onerror"] = null;
  frames: number[] = [];
  messages: Array<{ type: string; from_ms?: number; to_ms?: number }> = [];
  finish = true;
  hello = { next_seq: 0, status: "live" as "live" | "paused" };
  constructor() {
    queueMicrotask(() => this.onopen?.({}));
  }
  message(value: ServerMessage) {
    this.onmessage?.({ data: JSON.stringify(value) });
  }
  send(data: string | ArrayBuffer) {
    if (typeof data !== "string") {
      this.frames.push(new DataView(data).getUint32(0));
      return;
    }
    const message = JSON.parse(data) as { type: string; last_seq: number };
    this.messages.push(message);
    if (message.type === "hello")
      queueMicrotask(() => this.message({ type: "hello_ack", ...this.hello }));
    if (message.type === "stop" && this.finish)
      queueMicrotask(() =>
        this.message({ type: "stopped", duration_ms: (message.last_seq + 1) * 100, gaps: [] }),
      );
  }
  close() {
    this.readyState = 3;
  }
}

afterEach(() => {
  vi.restoreAllMocks();
  focusManager.setFocused(undefined);
});

function setup(
  options: {
    existing?: RecordingSessionOut;
    manage?: boolean;
    micFailure?: boolean;
    finish?: boolean;
  } = {},
) {
  const store = new MemoryFrameStore();
  let samples: (block: Float32Array) => void = () => undefined;
  let interruption: (event: "muted" | "unmuted" | "ended") => void = () => undefined;
  let socket: Socket;
  const stopMic = vi.fn(async () => undefined);
  const releaseWake = vi.fn(async () => undefined);
  const runtime: RecorderRuntime = {
    store: () => store,
    microphone: vi.fn(async (onSamples, onInterruption) => {
      if (options.micFailure) throw new DOMException("denied", "NotAllowedError");
      samples = onSamples;
      interruption = onInterruption;
      return { sampleRate: 16_000, stop: stopMic };
    }),
    wake: vi.fn(async () => ({ release: releaseWake })),
    connection: (settings) =>
      new RecorderConnection({
        ...settings,
        socket: () => {
          socket = new Socket();
          socket.finish = options.finish ?? true;
          socket.hello = {
            next_seq: (options.existing?.last_seq ?? -1) + 1,
            status: options.existing?.status === "paused" ? "paused" : "live",
          };
          return socket;
        },
      }),
  };
  const api = fakeApi({
    [`GET /api/v1/lectures/${LECTURE_ID}`]: () => ({
      body: lecture({ viewer: { can_manage: options.manage ?? true } }),
    }),
    [`GET /api/v1/lectures/${LECTURE_ID}/live/state`]: () => ({
      body: { session: options.existing ?? null, segments: [] },
    }),
    [`POST /api/v1/lectures/${LECTURE_ID}/recording-sessions`]: () => ({
      status: 201,
      body: ticket,
    }),
    [`POST /api/v1/recording-sessions/${SESSION_ID}/ticket`]: () => ({
      body: { ...ticket, session: options.existing ?? session },
    }),
    [`POST /api/v1/recording-sessions/${SESSION_ID}/pause`]: () => ({
      body: { ...session, status: "paused" },
    }),
    [`POST /api/v1/recording-sessions/${SESSION_ID}/resume`]: () => ({ body: session }),
    [`POST /api/v1/recording-sessions/${SESSION_ID}/stop`]: () => ({
      body: { ...session, status: "ended" },
    }),
  });
  let pauseGate: Promise<void> | null = null;
  const client = createApiClient("http://api.test", {
    fetch: async (input) => {
      if (input.url.endsWith("/pause") && pauseGate) await pauseGate;
      return api.fetch(input);
    },
  });
  const rendered = renderWithProviders(<RecorderPage lectureId={LECTURE_ID} runtime={runtime} />, {
    auth: {
      store: createMemoryStore({
        accessToken: "a",
        refreshToken: "r",
        expiresAt: Date.now() + 3_600_000,
      }),
      client,
    },
  });
  return {
    ...rendered,
    api,
    runtime,
    store,
    stopMic,
    releaseWake,
    socket: () => socket,
    samples: (block: Float32Array) => samples(block),
    interruption: (event: "muted" | "unmuted" | "ended") => interruption(event),
    holdPause: (gate: Promise<void>) => {
      pauseGate = gate;
    },
  };
}

async function begin(label = "Start recording") {
  const button = await screen.findByRole("button", { name: label });
  expect(button).toBeDisabled();
  await userEvent.click(screen.getByRole("checkbox"));
  await userEvent.click(button);
  await screen.findByText(/^Connected/);
}

describe("recorder page", () => {
  it("keeps students outside the recorder and never requests microphone access", async () => {
    const app = setup({ manage: false });
    expect(await screen.findByRole("heading", { name: "Course not found" })).toBeInTheDocument();
    expect(app.runtime.microphone).not.toHaveBeenCalled();
    expect(app.api.calls.some((call) => call.path.includes("live/state"))).toBe(false);
  });

  it("requires consent, captures frames, pauses privately, displays speech, and safely stops", async () => {
    const app = setup();
    await begin();
    expect(screen.getByText(/Demo transcript: sample sentences/)).toBeInTheDocument();
    expect(app.api.calls.find((call) => call.method === "POST")?.body).toEqual({
      consent_confirmed: true,
    });
    await act(async () => app.samples(new Float32Array(3201).fill(0.2)));
    await waitFor(() => expect(app.socket().frames).toEqual([0, 1]));
    await userEvent.click(screen.getByRole("button", { name: "Pause" }));
    await screen.findByRole("button", { name: "Resume" });
    await act(async () => app.samples(new Float32Array(3201).fill(0.2)));
    expect(app.socket().frames).toEqual([0, 1]);
    await userEvent.click(screen.getByRole("button", { name: "Resume" }));
    await act(async () => {
      app.socket().message({ type: "partial", text: "Un espace", start_ms: 0 });
    });
    expect(screen.getByLabelText("Speech being recognized")).toHaveTextContent("Un espace");
    await act(async () =>
      app
        .socket()
        .message({ type: "final", seq: 1, text: "Un espace vectoriel.", start_ms: 0, end_ms: 200 }),
    );
    expect(screen.getByText("Un espace vectoriel.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Speech being recognized")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Stop recording" }));
    expect(await screen.findByText("Recording safe")).toBeInTheDocument();
    expect(await app.store.count()).toBe(0);
    expect(app.stopMic).toHaveBeenCalledTimes(2);
    expect(app.releaseWake).toHaveBeenCalledTimes(2);
  });

  it("renews an existing session, resends IndexedDB frames and preserves sequence numbers", async () => {
    const app = setup({ existing: { ...session, last_seq: 7 } });
    await app.store.put(9, new Uint8Array(3200));
    await begin("Continue recording");
    await act(async () => app.samples(new Float32Array(1601)));
    await waitFor(() => expect(app.socket().frames).toEqual([9, 10]));
    expect(app.api.calls.some((call) => call.path.endsWith("/ticket"))).toBe(true);
    expect(
      app.api.calls.some(
        (call) => call.method === "POST" && call.path.endsWith("/recording-sessions"),
      ),
    ).toBe(false);
  });

  it("does not create a recording when microphone permission is denied", async () => {
    const app = setup({ micFailure: true });
    await userEvent.click(await screen.findByRole("checkbox"));
    await userEvent.click(screen.getByRole("button", { name: "Start recording" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not open the microphone");
    expect(app.api.calls.some((call) => call.method === "POST")).toBe(false);
  });

  it("offers API stop while waiting for buffered audio and never claims it is safe", async () => {
    const app = setup({ finish: false });
    await begin();
    await act(async () => app.samples(new Float32Array(1601)));
    await userEvent.click(screen.getByRole("button", { name: "Stop recording" }));
    await userEvent.click(await screen.findByRole("button", { name: "Stop without waiting" }));
    expect(await screen.findByText(/Recording ended without waiting/)).toBeInTheDocument();
    expect(app.api.calls.some((call) => call.path.endsWith("/stop"))).toBe(true);
    expect(screen.queryByText("Recording safe")).not.toBeInTheDocument();
    expect(await app.store.count()).toBeGreaterThan(0);
  });

  it("warns about a muted microphone and releases capture resources on unmount", async () => {
    const app = setup();
    await begin();
    act(() => app.interruption("muted"));
    expect(await screen.findByText(/The microphone was interrupted/)).toBeInTheDocument();
    app.unmount();
    await waitFor(() => expect(app.stopMic).toHaveBeenCalledOnce());
    expect(app.socket().readyState).toBe(3);
  });

  it("keeps recovered paused recordings paused until Resume", async () => {
    const app = setup({ existing: { ...session, status: "paused", last_seq: 4 } });
    await begin("Continue recording");
    await act(async () => app.samples(new Float32Array(1601)));
    expect(app.socket().frames).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: "Resume" }));
    await act(async () => app.samples(new Float32Array(1601)));
    await waitFor(() => expect(app.socket().frames).toEqual([5]));
  });

  it("warns on backgrounding, reacquires wake lock, and reports capture deficits", async () => {
    let now = 0;
    vi.spyOn(performance, "now").mockImplementation(() => now);
    const visible = vi.spyOn(document, "visibilityState", "get");
    const app = setup();
    await begin();
    visible.mockReturnValue("hidden");
    fireEvent(document, new Event("visibilitychange"));
    expect(
      await screen.findByText(/Recording may pause when this page is hidden/),
    ).toBeInTheDocument();
    now = 2500;
    visible.mockReturnValue("visible");
    fireEvent(document, new Event("visibilitychange"));
    expect(
      await screen.findByText(/An interruption in microphone capture was detected/),
    ).toBeInTheDocument();
    expect(app.socket().messages).toContainEqual({ type: "capture_gap", from_ms: 0, to_ms: 2500 });
    await waitFor(() => expect(app.runtime.wake).toHaveBeenCalledTimes(2));
  });

  it("pauses a session after the microphone ends and obtains a new microphone on resume", async () => {
    const app = setup();
    await begin();
    act(() => app.interruption("ended"));
    const resume = await screen.findByRole("button", { name: "Resume" });
    expect(screen.getByText(/The microphone stopped/)).toBeInTheDocument();
    await userEvent.click(resume);
    await screen.findByRole("button", { name: "Pause" });
    expect(app.runtime.microphone).toHaveBeenCalledTimes(2);
    expect(app.api.calls.some((call) => call.path.endsWith("/pause"))).toBe(true);
  });

  it("keeps capturing and buffering when focus refetches fail with cached lecture data", async () => {
    const app = setup();
    await begin();
    const lectureFailure = vi.fn(() => problem("service-unavailable", 503));
    const liveFailure = vi.fn(() => problem("service-unavailable", 503));
    app.api.routes[`GET /api/v1/lectures/${LECTURE_ID}`] = lectureFailure;
    app.api.routes[`GET /api/v1/lectures/${LECTURE_ID}/live/state`] = liveFailure;
    focusManager.setFocused(false);
    await act(async () => focusManager.setFocused(true));
    await waitFor(() => {
      expect(lectureFailure).toHaveBeenCalled();
      expect(liveFailure).toHaveBeenCalled();
    });
    await act(async () => app.samples(new Float32Array(1601)));
    await waitFor(() => expect(app.socket().frames).toEqual([0]));
    expect(await app.store.count()).toBe(1);
    expect(app.stopMic).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Pause" })).toBeInTheDocument();
  });

  it("keeps a privacy pause local when the API fails and closes a microphone opened by a failed resume", async () => {
    const app = setup();
    await begin();
    await act(async () => app.samples(new Float32Array(1601)));
    app.api.routes[`POST /api/v1/recording-sessions/${SESSION_ID}/pause`] = () => {
      expect(app.stopMic).toHaveBeenCalledOnce();
      return problem("service-unavailable", 503);
    };
    await userEvent.click(screen.getByRole("button", { name: "Pause" }));
    await screen.findByRole("alert");
    const resume = screen.getByRole("button", { name: "Resume" });
    expect(resume).toBeEnabled();
    await act(async () => {
      app.socket().message({ type: "status", status: "live" });
      app.samples(new Float32Array(3201));
    });
    expect(app.socket().frames).toEqual([0]);
    expect(screen.getByText(/^Connected/)).toHaveTextContent("Paused");
    app.api.routes[`POST /api/v1/recording-sessions/${SESSION_ID}/resume`] = () =>
      problem("service-unavailable", 503);
    await userEvent.click(resume);
    await waitFor(() => expect(app.stopMic).toHaveBeenCalledTimes(2));
    expect(app.runtime.microphone).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("button", { name: "Resume" })).toBeEnabled();
    await act(async () => app.samples(new Float32Array(3201)));
    expect(app.socket().frames).toEqual([0]);
    expect(await app.store.count()).toBe(1);
  });

  it("serializes automatic microphone pause before allowing Resume", async () => {
    const app = setup();
    await begin();
    let finishPause!: () => void;
    app.holdPause(
      new Promise<void>((resolve) => {
        finishPause = resolve;
      }),
    );
    act(() => app.interruption("ended"));
    const resume = await screen.findByRole("button", { name: "Resume" });
    expect(resume).toBeDisabled();
    await userEvent.click(resume);
    expect(app.runtime.microphone).toHaveBeenCalledOnce();
    await act(async () => finishPause());
    await waitFor(() => expect(resume).toBeEnabled());
    await userEvent.click(resume);
    await screen.findByRole("button", { name: "Pause" });
    await act(async () => app.samples(new Float32Array(1601)));
    await waitFor(() => expect(app.socket().frames).toEqual([0]));
    expect(app.runtime.microphone).toHaveBeenCalledTimes(2);
  });

  it("does not open an orphan socket if unmounted while reading the persisted sequence", async () => {
    const app = setup();
    let finishRead!: (value: number) => void;
    const read = vi.spyOn(app.store, "maxSeq").mockImplementation(
      () =>
        new Promise<number>((resolve) => {
          finishRead = resolve;
        }),
    );
    await userEvent.click(await screen.findByRole("checkbox"));
    await userEvent.click(screen.getByRole("button", { name: "Start recording" }));
    await waitFor(() => expect(read).toHaveBeenCalled());
    app.unmount();
    await act(async () => finishRead(-1));
    expect(app.socket()).toBeUndefined();
    expect(app.stopMic).toHaveBeenCalledOnce();
    expect(app.runtime.wake).not.toHaveBeenCalled();
  });

  it("releases a wake lock that resolves after the recorder unmounts", async () => {
    const app = setup();
    let finishWake!: (lock: { release(): Promise<void> }) => void;
    vi.mocked(app.runtime.wake).mockImplementation(
      () =>
        new Promise((resolve) => {
          finishWake = resolve;
        }),
    );
    await begin();
    await waitFor(() => expect(app.runtime.wake).toHaveBeenCalled());
    app.unmount();
    const release = vi.fn(async () => undefined);
    await act(async () => finishWake({ release }));
    expect(release).toHaveBeenCalledOnce();
    expect(app.stopMic).toHaveBeenCalledOnce();
  });
});
