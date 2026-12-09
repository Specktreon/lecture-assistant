import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { createMemoryStore } from "@/lib/auth/token-store";
import { LECTURE_ID } from "@/test/course-fixtures";
import { fakeApi, ME_STUDENT, problem } from "@/test/fake-api";
import { renderWithProviders } from "@/test/render";

import { SlidesSection } from "./slides-section";

vi.mock("next/navigation", () => ({ useRouter: () => ({}), usePathname: () => "/" }));

const base = `/api/v1/lectures/${LECTURE_ID}`;
const session = () => ({ accessToken: "a", refreshToken: "r", expiresAt: Date.now() + 3_600_000 });
const SLIDES = {
  page_count: 12,
  pages_with_text: 11,
  size_bytes: 2048,
  uploaded_at: "2026-12-09T10:00:00Z",
};

function setup(manage: boolean, routes: Parameters<typeof fakeApi>[0]) {
  const api = fakeApi({ "GET /api/v1/me": () => ({ body: ME_STUDENT }), ...routes });
  renderWithProviders(<SlidesSection lectureId={LECTURE_ID} manage={manage} />, {
    auth: { store: createMemoryStore(session()), client: api.client },
  });
  return api;
}

describe("SlidesSection", () => {
  it("lets staff upload a PDF", async () => {
    let stored: typeof SLIDES | null = null;
    const api = setup(true, {
      [`GET ${base}/slides`]: () => (stored ? { body: stored } : problem("not-found", 404)),
      [`PUT ${base}/slides`]: () => {
        stored = SLIDES;
        return { body: SLIDES };
      },
    });
    const user = userEvent.setup();
    expect(await screen.findByText("No slides yet.")).toBeInTheDocument();
    await user.upload(
      screen.getByLabelText("PDF file"),
      new File(["%PDF-1.4"], "slides.pdf", { type: "application/pdf" }),
    );
    await user.click(screen.getByRole("button", { name: "Upload the slides" }));
    expect(await screen.findByText(/12 pages, 11 with text/)).toBeInTheDocument();
    const put = api.calls.find((call) => call.method === "PUT");
    expect(put?.headers.get("content-type")).toBe("application/pdf");
    expect((put?.body as ArrayBuffer).byteLength).toBe(8);
    expect(screen.getByRole("button", { name: "Delete the slides" })).toBeInTheDocument();
  });

  it("shows the API error for an unreadable PDF", async () => {
    setup(true, {
      [`GET ${base}/slides`]: () => problem("not-found", 404),
      [`PUT ${base}/slides`]: () => problem("invalid-slides", 422),
    });
    const user = userEvent.setup();
    await user.upload(
      await screen.findByLabelText("PDF file"),
      new File(["nope"], "slides.pdf", { type: "application/pdf" }),
    );
    await user.click(screen.getByRole("button", { name: "Upload the slides" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("not a readable PDF");
  });

  it("offers students a download only when slides are available", async () => {
    setup(false, { [`GET ${base}/slides`]: () => ({ body: SLIDES }) });
    expect(await screen.findByRole("button", { name: "Download the slides" })).toBeInTheDocument();
    expect(screen.queryByLabelText("PDF file")).not.toBeInTheDocument();
  });

  it("shows nothing to students before publication", async () => {
    const api = setup(false, { [`GET ${base}/slides`]: () => problem("not-found", 404) });
    await waitFor(() => expect(api.calls.some((call) => call.path.endsWith("/slides"))).toBe(true));
    expect(screen.queryByRole("heading", { name: "Slides" })).not.toBeInTheDocument();
  });
});
