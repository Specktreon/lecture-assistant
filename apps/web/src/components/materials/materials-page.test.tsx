import type { MaterialsView, TranscriptView } from "@lecture-assistant/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { createMemoryStore } from "@/lib/auth/token-store";
import { LECTURE_ID, lecture } from "@/test/course-fixtures";
import { fakeApi, problem } from "@/test/fake-api";
import { renderWithProviders } from "@/test/render";
import { MaterialsPage } from "./materials-page";
import { StudyPage } from "./study-page";

const BASE = `/api/v1/lectures/${LECTURE_ID}`;
const CARD = "00000000-0000-4000-8000-0000000000c1";
const DOUBTED = "00000000-0000-4000-8000-0000000000c2";

function draft(overrides: Partial<MaterialsView> = {}): MaterialsView {
  return {
    language: "fr",
    published_at: null,
    can_edit: true,
    notes: {
      version: 3,
      author_type: "ai",
      created_at: "2026-12-09T10:00:00Z",
      content: {
        sections: [
          {
            id: "s1",
            title: "Espaces vectoriels",
            blocks: [
              {
                id: "b1",
                kind: "definition",
                text: "Un espace vectoriel est stable par combinaison linéaire.",
                sources: [0],
                verdict: "supported",
                reason: null,
                uncertain: false,
                resolved: false,
              },
              {
                id: "b2",
                kind: "key_point",
                text: "Toute base a le même cardinal.",
                sources: [1],
                verdict: "unsupported",
                reason: "La transcription ne le dit pas.",
                uncertain: false,
                resolved: false,
              },
            ],
          },
        ],
      },
    },
    summary: {
      version: 1,
      author_type: "ai",
      created_at: "2026-12-09T10:00:00Z",
      content: {
        points: [
          {
            id: "p1",
            text: "Le cours définit les espaces vectoriels.",
            sources: [0],
            verdict: "supported",
            reason: null,
            uncertain: false,
            resolved: false,
          },
        ],
      },
    },
    cards: [
      {
        id: CARD,
        question: "Qu'est-ce qu'un espace vectoriel ?",
        answer: "Un ensemble stable par combinaison linéaire.",
        sources: [0],
        status: "pending",
        verdict: "supported",
        reason: null,
        ai_generated: true,
      },
      {
        id: DOUBTED,
        question: "Combien de bases ?",
        answer: "Une seule.",
        sources: [1],
        status: "pending",
        verdict: "unsupported",
        reason: "Non dit.",
        ai_generated: true,
      },
    ],
    flagged: 2,
    pending_cards: 2,
    generation: {
      status: "succeeded",
      attempts: 1,
      error: null,
      updated_at: "2026-12-09T10:00:00Z",
    },
    model: "ollama/qwen2.5:7b",
    ...overrides,
  };
}

const transcript = (): TranscriptView => ({
  transcript: null,
  published_at: "2026-12-09T10:00:00Z",
  can_edit: false,
  has_more: false,
  audio_deleted: false,
  translating: false,
  segments: [
    { seq: 0, start_ms: 61_000, end_ms: 62_000, text: "a", recording_session_id: null },
    { seq: 1, start_ms: 125_000, end_ms: 126_000, text: "b", recording_session_id: null },
  ],
});

function setup(routes: Parameters<typeof fakeApi>[0], page: "materials" | "study" = "materials") {
  const api = fakeApi({
    [`GET ${BASE}`]: () => ({ body: lecture() }),
    [`GET ${BASE}/transcript`]: () => ({ body: transcript() }),
    ...routes,
  });
  const store = createMemoryStore({
    accessToken: "token",
    refreshToken: "r",
    expiresAt: Date.now() + 3_600_000,
  });
  renderWithProviders(
    page === "materials" ? (
      <MaterialsPage lectureId={LECTURE_ID} />
    ) : (
      <StudyPage lectureId={LECTURE_ID} />
    ),
    { auth: { store, client: api.client } },
  );
  return api;
}

describe("MaterialsPage", () => {
  it("tells students when the materials are not published", async () => {
    setup({ [`GET ${BASE}/materials`]: () => problem("materials-not-published", 404) });
    expect(await screen.findByText(/has not published the study materials/)).toBeInTheDocument();
  });

  it("shows students the published notes with citations into the transcript", async () => {
    setup({
      [`GET ${BASE}/materials`]: () => ({
        body: draft({ can_edit: false, published_at: "2026-12-09T12:00:00Z", flagged: 0 }),
      }),
    });
    expect(await screen.findByRole("heading", { name: "Espaces vectoriels" })).toBeInTheDocument();
    const cite = await screen.findByRole("link", { name: "Transcript at 00:01:01" });
    expect(cite).toHaveAttribute("href", `/lectures/${LECTURE_ID}/transcript#line-0`);
    expect(screen.queryByText(/Fact check/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Publish" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("tab", { name: "Flashcards" }));
    expect(screen.getByRole("link", { name: "Study the flashcards" })).toHaveAttribute(
      "href",
      `/lectures/${LECTURE_ID}/flashcards`,
    );
  });

  it("highlights doubted items and blocks publishing until the teacher decides", async () => {
    const api = setup({
      [`GET ${BASE}/materials`]: () => ({ body: draft() }),
      [`PUT ${BASE}/materials/notes`]: () => ({ body: draft().notes! }),
      [`PATCH ${BASE}/flashcards/${DOUBTED}`]: () => ({ body: draft().cards[1]! }),
    });
    expect(await screen.findByText(/2 items need your decision/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Publish" })).toBeDisabled();
    expect(
      screen.getByText(/Fact check: not found in the transcript. La transcription ne le dit pas./),
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Edit notes" }));
    await userEvent.click(screen.getByLabelText("Keep as is: I checked it"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(api.calls.some((call) => call.path === `${BASE}/materials/notes`)).toBe(true),
    );
    const saved = api.calls.find((call) => call.path === `${BASE}/materials/notes`)!.body as {
      base_version: number;
      sections: { blocks: { id: string; resolved: boolean }[] }[];
    };
    expect(saved.base_version).toBe(3);
    expect(saved.sections[0]!.blocks.map((b) => [b.id, b.resolved])).toEqual([
      ["b1", false],
      ["b2", true],
    ]);

    await userEvent.click(screen.getByRole("tab", { name: "Flashcards" }));
    const doubted = screen.getByText("Combien de bases ?").closest("li")!;
    await userEvent.click(within(doubted).getByRole("button", { name: "Reject" }));
    await waitFor(() =>
      expect(api.calls.find((call) => call.path === `${BASE}/flashcards/${DOUBTED}`)?.body).toEqual(
        { status: "rejected" },
      ),
    );
  });

  it("says when the drafts are being generated", async () => {
    setup({
      [`GET ${BASE}/materials`]: () => ({
        body: draft({
          notes: null,
          summary: null,
          cards: [],
          flagged: 0,
          generation: {
            status: "running",
            attempts: 1,
            error: null,
            updated_at: "2026-12-09T10:00:00Z",
          },
        }),
      }),
    });
    expect(await screen.findAllByText(/The AI is drafting notes/)).not.toHaveLength(0);
    expect(screen.getByRole("button", { name: "Generate again" })).toBeDisabled();
  });
});

describe("StudyPage", () => {
  it("shows due cards one by one and records each rating", async () => {
    const api = setup(
      {
        [`GET ${BASE}/flashcards/study`]: () => ({
          body: {
            due: 1,
            cards: [
              {
                id: CARD,
                question: "Qu'est-ce qu'une base ?",
                answer: "Une famille libre et génératrice.",
                sources: [0],
                due_at: null,
                reps: 0,
              },
              {
                id: DOUBTED,
                question: "Pas encore due",
                answer: "x",
                sources: [],
                due_at: "2099-01-01T00:00:00Z",
                reps: 3,
              },
            ],
          },
        }),
        [`POST ${BASE}/flashcards/${CARD}/reviews`]: () => ({
          status: 201,
          body: {
            card_id: CARD,
            rating: "good",
            due_at: "2026-12-10T10:00:00Z",
            interval_days: 1,
          },
        }),
      },
      "study",
    );
    expect(await screen.findByText("Card 1 of 1")).toBeInTheDocument();
    expect(screen.queryByText("Une famille libre et génératrice.")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show the answer" }));
    expect(screen.getByText("Une famille libre et génératrice.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Good" }));

    expect(await screen.findByText(/Well done: 1 card reviewed/)).toBeInTheDocument();
    expect(
      api.calls.find((call) => call.path === `${BASE}/flashcards/${CARD}/reviews`)?.body,
    ).toEqual({ rating: "good" });
    await userEvent.click(screen.getByRole("button", { name: "Practise all cards" }));
    expect(screen.getByText("Card 1 of 2")).toBeInTheDocument();
  });

  it("tells students when the flashcards are not published", async () => {
    setup(
      { [`GET ${BASE}/flashcards/study`]: () => problem("materials-not-published", 404) },
      "study",
    );
    expect(await screen.findByText(/has not published the flashcards/)).toBeInTheDocument();
  });
});
