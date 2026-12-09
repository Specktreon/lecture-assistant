import type { TranscriptView } from "@lecture-assistant/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { createMemoryStore } from "@/lib/auth/token-store";
import { LECTURE_ID, lecture } from "@/test/course-fixtures";
import { fakeApi, problem } from "@/test/fake-api";
import { renderWithProviders } from "@/test/render";
import { TranscriptPage } from "./transcript-page";

const SESSION = "00000000-0000-4000-8000-0000000000e1";
const FINAL = "00000000-0000-4000-8000-0000000000f1";
const CORRECTED = "00000000-0000-4000-8000-0000000000f2";
const BASE = `/api/v1/lectures/${LECTURE_ID}/transcript`;

function staffView(overrides: Partial<TranscriptView> = {}): TranscriptView {
  return {
    transcript: {
      id: FINAL,
      kind: "final",
      version: 1,
      model: "replay-batch",
      created_at: "2026-12-08T10:00:00Z",
    },
    published_at: null,
    can_edit: true,
    has_more: false,
    audio_deleted: false,
    translating: false,
    segments: [
      {
        seq: 0,
        start_ms: 0,
        end_ms: 900,
        text: "Bonjour à tous.",
        recording_session_id: SESSION,
        confidence: 0.9,
        words: [
          { text: "Bonjour", start_ms: 0, end_ms: 400, probability: 0.95 },
          { text: "à", start_ms: 400, end_ms: 500, probability: 0.2 },
          { text: "tous.", start_ms: 500, end_ms: 900, probability: 0.9 },
        ],
      },
      {
        seq: 1,
        start_ms: 61_000,
        end_ms: 62_000,
        text: "Deuxième phrase.",
        recording_session_id: SESSION,
        confidence: 0.9,
        words: [],
      },
    ],
    processing: {
      status: "succeeded",
      attempts: 1,
      error: null,
      updated_at: "2026-12-08T10:00:00Z",
    },
    recordings: [
      {
        id: "00000000-0000-4000-8000-0000000000a9",
        recording_session_id: SESSION,
        duration_ms: 62_000,
        url: "/api/v1/audio/signed-token",
        expires_at: "2026-12-08T11:00:00Z",
        delete_after: "2027-03-08T10:00:00Z",
      },
    ],
    ...overrides,
  };
}

function setup(routes: Parameters<typeof fakeApi>[0]) {
  const api = fakeApi({
    [`GET /api/v1/lectures/${LECTURE_ID}`]: () => ({ body: lecture() }),
    ...routes,
  });
  const store = createMemoryStore({
    accessToken: "token",
    refreshToken: "r",
    expiresAt: Date.now() + 3_600_000,
  });
  renderWithProviders(<TranscriptPage lectureId={LECTURE_ID} />, {
    auth: { store, client: api.client },
  });
  return api;
}

afterEach(() => {
  window.localStorage.clear();
  vi.restoreAllMocks();
});

describe("TranscriptPage", () => {
  it("tells students when the transcript is not published", async () => {
    setup({ [`GET ${BASE}`]: () => problem("transcript-not-published", 404) });

    expect(await screen.findByText(/has not published the transcript/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Transcript" })).toBeInTheDocument();
  });

  it("shows a published transcript read-only to students", async () => {
    setup({
      [`GET ${BASE}`]: () => ({
        body: staffView({
          can_edit: false,
          published_at: "2026-12-08T10:00:00Z",
          processing: null,
          recordings: [],
          segments: staffView().segments.map((line) => ({ ...line, words: [] })),
        }),
      }),
    });

    expect(await screen.findByText("Bonjour à tous.")).toBeInTheDocument();
    expect(screen.getByText("00:01:01")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Edit/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Publish" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Lecture recording")).not.toBeInTheDocument();
  });

  it("underlines uncertain words and plays a line from its time", async () => {
    const play = vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
    setup({ [`GET ${BASE}`]: () => ({ body: staffView() }) });

    const uncertain = await screen.findByText("à");
    expect(uncertain).toHaveClass("decoration-wavy");
    expect(within(uncertain).getByText("(uncertain)")).toHaveClass("sr-only");
    expect(screen.getByText(/Underlined words may be wrong/)).toBeInTheDocument();
    expect(screen.getByText("Final transcript, version 1")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Play the recording from 00:01:01" }));

    const player = screen.getByLabelText<HTMLAudioElement>("Lecture recording");
    expect(player.src).toBe("http://api.test/api/v1/audio/signed-token");
    expect(player.currentTime).toBe(61);
    expect(play).toHaveBeenCalled();
  });

  it("saves a correction against the version on screen and keeps the new id", async () => {
    const api = setup({
      [`GET ${BASE}`]: () => ({ body: staffView() }),
      [`PATCH ${BASE}/segments/1`]: (call) => ({
        body: {
          transcript: {
            ...staffView().transcript!,
            id: CORRECTED,
            kind: "corrected",
          },
          segment: {
            ...staffView().segments[1]!,
            text: (call.body as { text: string }).text,
          },
        },
      }),
      [`PATCH ${BASE}/segments/0`]: () => ({ body: {} }),
    });

    await userEvent.click(await screen.findByRole("button", { name: "Edit the line at 00:01:01" }));
    const field = screen.getByLabelText("Text of the line at 00:01:01");
    expect(field).toHaveFocus();
    await userEvent.clear(field);
    await userEvent.type(field, "Seconde phrase.");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("Seconde phrase.")).toBeInTheDocument();
    expect(screen.getByText("Correction saved.")).toBeInTheDocument();
    expect(screen.getByText("Corrected transcript, version 1")).toBeInTheDocument();
    const patch = api.calls.find((call) => call.method === "PATCH");
    expect(patch?.body).toEqual({ transcript_id: FINAL, text: "Seconde phrase." });
  });

  it("explains a stale version and reloads it", async () => {
    const api = setup({
      [`GET ${BASE}`]: () => ({ body: staffView() }),
      [`PATCH ${BASE}/segments/1`]: () => problem("transcript-changed", 409),
    });

    await userEvent.click(await screen.findByRole("button", { name: "Edit the line at 00:01:01" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/changed since you opened it/);
    await waitFor(() =>
      expect(api.calls.filter((call) => call.path.startsWith(BASE + "?")).length).toBe(2),
    );
  });

  it("cancels an edit with Escape", async () => {
    setup({ [`GET ${BASE}`]: () => ({ body: staffView() }) });

    await userEvent.click(await screen.findByRole("button", { name: "Edit the line at 00:01:01" }));
    await userEvent.keyboard("{Escape}");

    expect(screen.queryByLabelText("Text of the line at 00:01:01")).not.toBeInTheDocument();
    expect(screen.getByText("Deuxième phrase.")).toBeInTheDocument();
  });

  it("publishes and shows processing and failure states", async () => {
    let published: string | null = null;
    const api = setup({
      [`GET ${BASE}`]: () => ({ body: staffView({ published_at: published }) }),
      [`POST ${BASE}/publish`]: () => {
        published = "2026-12-08T12:00:00Z";
        return { body: { published_at: published } };
      },
    });

    expect(await screen.findByText(/Not published/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Publish" }));

    expect(await screen.findByRole("button", { name: "Unpublish" })).toBeInTheDocument();
    expect(screen.getByText(/Students can read it/)).toBeInTheDocument();
    expect(api.calls.some((call) => call.path === `${BASE}/publish`)).toBe(true);
  });

  it("shows a failed job with a retry", async () => {
    const api = setup({
      [`GET ${BASE}`]: () => ({
        body: staffView({
          processing: {
            status: "failed",
            attempts: 3,
            error: "RuntimeError",
            updated_at: "2026-12-08T10:00:00Z",
          },
        }),
      }),
      [`POST ${BASE}/reprocess`]: () => ({
        status: 202,
        body: { status: "pending", attempts: 0, error: null, updated_at: "2026-12-08T10:00:00Z" },
      }),
    });

    expect(await screen.findByText(/could not be made/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Transcribe again" }));
    await waitFor(() =>
      expect(api.calls.some((call) => call.path === `${BASE}/reprocess`)).toBe(true),
    );
  });

  it("says when the final transcript is still being prepared", async () => {
    setup({
      [`GET ${BASE}`]: () => ({
        body: staffView({
          transcript: { ...staffView().transcript!, kind: "live" },
          processing: {
            status: "running",
            attempts: 1,
            error: null,
            updated_at: "2026-12-08T10:00:00Z",
          },
        }),
      }),
    });

    expect(await screen.findByText(/being prepared/)).toBeInTheDocument();
    expect(screen.getByText("Live transcript, version 1")).toBeInTheDocument();
  });

  it("reads a published transcript in another language, original underneath", async () => {
    const user = userEvent.setup();
    const student = staffView({
      can_edit: false,
      published_at: "2026-12-08T12:00:00Z",
      processing: null,
      recordings: [],
    });
    const api = setup({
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
            {
              code: "en",
              name: "English",
              native_name: "English",
              rtl: false,
              enabled_for_live: true,
            },
          ],
        },
      }),
      [`GET ${BASE}`]: (call) => ({
        body: call.path.includes("lang=en")
          ? {
              ...student,
              translations: [{ seq_from: 0, seq_to: 1, lang: "en", text: "Hello all. Second." }],
            }
          : student,
      }),
    });
    await user.selectOptions(await screen.findByLabelText("Read in"), "en");
    const translated = await screen.findByText("Hello all. Second.");
    expect(translated).toHaveAttribute("lang", "en");
    expect(translated).toHaveAttribute("dir", "ltr");
    expect(screen.getByText("Deuxième phrase.")).toHaveClass("text-muted-foreground");
    expect(api.calls.some((call) => call.path.includes("lang=en"))).toBe(true);
    await user.click(screen.getByLabelText("Hide the original"));
    expect(screen.queryByText("Deuxième phrase.")).toBeNull();
  });

  async function readInEnglish(translating: boolean) {
    const user = userEvent.setup();
    const student = staffView({
      can_edit: false,
      published_at: "2026-12-08T12:00:00Z",
      processing: null,
      recordings: [],
    });
    setup({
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
            {
              code: "en",
              name: "English",
              native_name: "English",
              rtl: false,
              enabled_for_live: true,
            },
          ],
        },
      }),
      [`GET ${BASE}`]: (call) => ({
        body: call.path.includes("lang=en")
          ? {
              ...student,
              translating,
              translations: [{ seq_from: 0, seq_to: 0, lang: "en", text: "Hello all." }],
            }
          : student,
      }),
    });
    await user.selectOptions(await screen.findByLabelText("Read in"), "en");
  }

  it("says when the chosen language is still being translated", async () => {
    await readInEnglish(true);

    expect(await screen.findByText(/still being translated into English/)).toBeInTheDocument();
  });

  it("says how many lines have no translation once translation is over", async () => {
    await readInEnglish(false);

    expect(
      await screen.findByText("1 line has no English translation. The original is shown instead."),
    ).toBeInTheDocument();
  });

  it("says how long the audio is kept and deletes it on request", async () => {
    let deleted = false;
    const api = setup({
      [`GET ${BASE}`]: () => ({
        body: deleted ? staffView({ recordings: [], audio_deleted: true }) : staffView(),
      }),
      [`DELETE /api/v1/lectures/${LECTURE_ID}/audio`]: () => {
        deleted = true;
        return { status: 204 };
      },
    });

    expect(await screen.findByText(/kept until March 8, 2027/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Delete the recording now" }));
    await userEvent.click(screen.getByRole("button", { name: "Delete the recording" }));

    expect(
      await screen.findByText(
        "The recording of this lecture has been deleted. The transcript stays.",
      ),
    ).toBeInTheDocument();
    expect(api.calls.some((call) => call.method === "DELETE")).toBe(true);
  });
});
