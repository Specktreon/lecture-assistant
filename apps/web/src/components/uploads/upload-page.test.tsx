import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { createMemoryStore } from "@/lib/auth/token-store";
import { CHUNK_SAMPLES, chunkCount, toPcm16, uploadRecording } from "@/lib/uploads";
import { lecture, LECTURE_ID } from "@/test/course-fixtures";
import { fakeApi, ME_STUDENT, problem } from "@/test/fake-api";
import { renderWithProviders } from "@/test/render";

import { UploadPage } from "./upload-page";

vi.mock("next/navigation", () => ({ useRouter: () => ({}), usePathname: () => "/" }));

const SESSION = "00000000-0000-4000-8000-0000000000f1";
const base = `/api/v1/lectures/${LECTURE_ID}`;
const session = () => ({ accessToken: "a", refreshToken: "r", expiresAt: Date.now() + 3_600_000 });

function uploadRoutes(received: number[] = []) {
  return {
    "GET /api/v1/me": () => ({ body: ME_STUDENT }),
    [`GET ${base}`]: () => ({ body: lecture({ viewer: { can_manage: true } }) }),
    [`POST ${base}/uploads`]: () => ({
      status: 201,
      body: { session_id: SESSION, chunk_seconds: 30, max_chunks: 480, received },
    }),
    [`PUT ${base}/uploads/${SESSION}/chunks/0`]: () => ({ status: 204 }),
    [`PUT ${base}/uploads/${SESSION}/chunks/1`]: () => ({ status: 204 }),
    [`POST ${base}/uploads/${SESSION}/complete`]: () => ({
      body: { session_id: SESSION, chunk_seconds: 30, max_chunks: 480, received: [0, 1] },
    }),
  };
}

describe("toPcm16", () => {
  it("clips and scales float samples", () => {
    expect(Array.from(toPcm16(new Float32Array([0, 1, -1, 2, -0.5])))).toEqual([
      0, 32767, -32768, 32767, -16384,
    ]);
  });
});

describe("uploadRecording", () => {
  it("sends 30-second pieces, skips received ones and completes", async () => {
    const api = fakeApi(uploadRoutes([0]));
    const pcm = new Int16Array(CHUNK_SAMPLES + 100);
    const progress: number[] = [];
    await uploadRecording(api.client, LECTURE_ID, pcm, (p) => progress.push(p.sent));
    const puts = api.calls.filter((call) => call.method === "PUT");
    expect(puts.map((call) => call.path)).toEqual([`${base}/uploads/${SESSION}/chunks/1`]);
    expect((puts[0]?.body as ArrayBuffer).byteLength).toBe(200);
    expect(puts[0]?.headers.get("content-type")).toBe("application/octet-stream");
    expect(api.calls.at(-1)?.body).toEqual({ chunks: 2 });
    expect(progress).toEqual([1, 2]);
    expect(chunkCount(pcm)).toBe(2);
  });

  it("retries a failing piece, then gives up on a client error", async () => {
    let attempts = 0;
    const api = fakeApi({
      ...uploadRoutes(),
      [`PUT ${base}/uploads/${SESSION}/chunks/0`]: () => {
        attempts += 1;
        return attempts < 2 ? problem("upstream", 503) : { status: 204 };
      },
      [`PUT ${base}/uploads/${SESSION}/chunks/1`]: () => problem("invalid-chunk", 422),
    });
    const pcm = new Int16Array(CHUNK_SAMPLES + 10);
    await expect(
      uploadRecording(api.client, LECTURE_ID, pcm, () => {}, { pause: 0 }),
    ).rejects.toThrow();
    expect(attempts).toBe(2);
    expect(api.calls.some((call) => call.path.endsWith("/complete"))).toBe(false);
  });
});

describe("UploadPage", () => {
  it("needs a file and consent, then uploads and links to the transcript", async () => {
    const api = fakeApi(uploadRoutes());
    const decode = vi.fn(async () => new Int16Array(CHUNK_SAMPLES + 5));
    renderWithProviders(<UploadPage lectureId={LECTURE_ID} deps={{ decode }} />, {
      auth: { store: createMemoryStore(session()), client: api.client },
    });
    const user = userEvent.setup();
    const button = await screen.findByRole("button", { name: "Upload" });
    expect(button).toBeDisabled();
    await user.upload(
      screen.getByLabelText("Audio or video file"),
      new File(["x"], "lecture.m4a", { type: "audio/mp4" }),
    );
    expect(button).toBeDisabled();
    await user.click(screen.getByRole("checkbox"));
    await user.click(button);
    expect(await screen.findByRole("link", { name: "Open the transcript" })).toHaveAttribute(
      "href",
      `/lectures/${LECTURE_ID}/transcript`,
    );
    expect(decode).toHaveBeenCalledOnce();
    expect(api.calls.filter((call) => call.method === "PUT")).toHaveLength(2);
  });

  it("explains a file the browser cannot read", async () => {
    const api = fakeApi(uploadRoutes());
    const decode = vi.fn(async () => {
      throw new Error("EncodingError");
    });
    renderWithProviders(<UploadPage lectureId={LECTURE_ID} deps={{ decode }} />, {
      auth: { store: createMemoryStore(session()), client: api.client },
    });
    const user = userEvent.setup();
    await user.upload(
      await screen.findByLabelText("Audio or video file"),
      new File(["x"], "notes.txt", { type: "audio/mpeg" }),
    );
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: "Upload" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("cannot read this file");
    await waitFor(() => expect(api.calls.some((call) => call.method === "POST")).toBe(false));
  });

  it("is not available to students", async () => {
    const api = fakeApi({
      ...uploadRoutes(),
      [`GET ${base}`]: () => ({ body: lecture() }),
    });
    renderWithProviders(<UploadPage lectureId={LECTURE_ID} />, {
      auth: { store: createMemoryStore(session()), client: api.client },
    });
    expect(await screen.findByRole("heading", { level: 1 })).not.toHaveTextContent(
      "Upload a recording",
    );
  });
});
