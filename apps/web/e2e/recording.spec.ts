import { expect, test, type Page } from "@playwright/test";

import { accessToken, ADMIN_EMAIL, ADMIN_PASSWORD, API_URL, signIn } from "./support";

async function prepareLecture(page: Page) {
  await signIn(page, ADMIN_EMAIL, ADMIN_PASSWORD);
  const headers = { Authorization: `Bearer ${await accessToken(page)}` };
  const course = await page.request.post(`${API_URL}/api/v1/courses`, {
    headers,
    data: { title: `Recording course ${Date.now()}` },
  });
  expect(course.status()).toBe(201);
  const courseId = ((await course.json()) as { id: string }).id;
  const lecture = await page.request.post(`${API_URL}/api/v1/courses/${courseId}/lectures`, {
    headers,
    data: {
      title: "Recorded vector spaces",
      source_language: "en",
      scheduled_start: "2030-01-07T09:00:00Z",
    },
  });
  expect(lecture.status()).toBe(201);
  return { id: ((await lecture.json()) as { id: string }).id, headers };
}

test("staff record synthetic audio, pause, resume and safely stop with a saved transcript", async ({
  page,
}) => {
  test.skip(!ADMIN_PASSWORD, "E2E_ADMIN_PASSWORD is not set (seed the admin first)");
  const { id, headers } = await prepareLecture(page);
  await page.goto(`/lectures/${id}`);
  await page.getByRole("link", { name: "Record", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Record lecture" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Start recording", exact: true })).toBeDisabled();
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Start recording", exact: true }).click();
  const transcript = page.getByRole("region", { name: "Transcript so far" });
  await expect(
    transcript.getByRole("listitem").filter({ hasText: "Welcome to our recorded lecture." }),
  ).toBeVisible();
  await expect(
    transcript.getByRole("listitem").filter({ hasText: "A vector space has a basis." }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Pause", exact: true }).click();
  await expect(page.getByRole("button", { name: "Resume", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Resume", exact: true }).click();
  await expect(page.getByRole("button", { name: "Pause", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Stop recording", exact: true }).click();
  await expect(page.getByText("Recording safe", { exact: true })).toBeVisible();

  const state = await page.request.get(`${API_URL}/api/v1/lectures/${id}/live/state`, { headers });
  expect(state.ok()).toBeTruthy();
  const saved = (await state.json()) as {
    session: { status: string; last_seq: number; duration_ms: number; gaps: unknown[] };
    segments: { seq: number; text: string }[];
  };
  expect(saved.session.status).toBe("ended");
  expect(saved.session.last_seq).toBeGreaterThanOrEqual(27);
  expect(saved.session.duration_ms).toBeGreaterThanOrEqual(2800);
  expect(saved.session.gaps).toEqual([]);
  expect(saved.segments.map((line) => line.text)).toContain("A vector space has a basis.");
});

test("a recording can continue after reloading the recorder page", async ({ page }) => {
  test.skip(!ADMIN_PASSWORD, "E2E_ADMIN_PASSWORD is not set (seed the admin first)");
  const { id, headers } = await prepareLecture(page);
  await page.goto(`/lectures/${id}/record`);
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Start recording", exact: true }).click();
  await expect(
    page
      .getByRole("region", { name: "Transcript so far" })
      .getByRole("listitem")
      .filter({ hasText: "Welcome to our recorded lecture." }),
  ).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: "Continue recording", exact: true })).toBeVisible();
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Continue recording", exact: true }).click();
  await expect(page.getByRole("button", { name: "Pause", exact: true })).toBeVisible();
  await expect
    .poll(async () => {
      const state = await page.request.get(`${API_URL}/api/v1/lectures/${id}/live/state`, {
        headers,
      });
      return ((await state.json()) as { session: { last_seq: number } }).session.last_seq;
    })
    .toBeGreaterThan(20);
  await page.getByRole("button", { name: "Stop recording", exact: true }).click();
  await expect(page.getByText("Recording safe", { exact: true })).toBeVisible();
  const state = await page.request.get(`${API_URL}/api/v1/lectures/${id}/live/state`, { headers });
  const saved = (await state.json()) as { segments: { seq: number }[] };
  const sequences = saved.segments.map((line) => line.seq);
  expect(new Set(sequences).size).toBe(sequences.length);
});

test("offline audio stays buffered and safe stop waits for reconnect replay", async ({
  page,
  context,
}) => {
  test.skip(!ADMIN_PASSWORD, "E2E_ADMIN_PASSWORD is not set (seed the admin first)");
  const { id, headers } = await prepareLecture(page);
  await page.goto(`/lectures/${id}/record`);
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Start recording", exact: true }).click();
  await expect(
    page
      .getByRole("region", { name: "Transcript so far" })
      .getByRole("listitem")
      .filter({ hasText: "Welcome to our recorded lecture." }),
  ).toBeVisible();
  const before = await page.request.get(`${API_URL}/api/v1/lectures/${id}/live/state`, { headers });
  const recordingId = ((await before.json()) as { session: { id: string } }).session.id;
  await context.setOffline(true);
  try {
    await expect
      .poll(
        () =>
          page.evaluate(async (sessionId) => {
            const database = await new Promise<IDBDatabase>((resolve, reject) => {
              const request = indexedDB.open("lecture-recorder", 1);
              request.onsuccess = () => resolve(request.result);
              request.onerror = () => reject(request.error);
            });
            try {
              return await new Promise<number>((resolve, reject) => {
                const transaction = database.transaction("frames", "readonly");
                const request = transaction
                  .objectStore("frames")
                  .count(IDBKeyRange.bound([sessionId, 0], [sessionId, Number.MAX_SAFE_INTEGER]));
                request.onsuccess = () => resolve(request.result);
                request.onerror = () => reject(request.error);
              });
            } finally {
              database.close();
            }
          }, recordingId),
        { timeout: 10_000 },
      )
      .toBeGreaterThanOrEqual(20);
    await page.getByRole("button", { name: "Stop recording", exact: true }).click();
  } finally {
    await context.setOffline(false);
  }
  await expect(page.getByText("Recording safe", { exact: true })).toBeVisible({ timeout: 20_000 });
  const state = await page.request.get(`${API_URL}/api/v1/lectures/${id}/live/state`, { headers });
  const saved = (await state.json()) as {
    session: { status: string; last_seq: number; gaps: unknown[] };
  };
  expect(saved.session.status).toBe("ended");
  expect(saved.session.last_seq).toBeGreaterThanOrEqual(30);
  expect(saved.session.gaps).toEqual([]);
});
