import { execFileSync } from "node:child_process";

import { expect, test, type Browser, type Page } from "@playwright/test";

import {
  accessToken,
  ADMIN_EMAIL,
  ADMIN_PASSWORD,
  API_URL,
  signIn,
  signUpAndVerify,
  uniqueEmail,
} from "./support";

/** Run due processing jobs now, as the worker would on its next poll (ADR 0020). */
function runJobs() {
  execFileSync(
    "uv",
    ["--directory", "../api", "run", "--no-sync", "python", "-m", "lecture_assistant.jobs"],
    {
      env: {
        ...process.env,
        ASR_PROVIDER: "replay",
        TRANSLATOR_PROVIDER: "fake",
        LLM_PROVIDER: "fake",
        ASR_REPLAY_SCRIPT: process.env.E2E_RECORDING_SCRIPT,
        AUDIO_STORE_DIR: process.env.E2E_AUDIO_STORE_DIR,
      },
      stdio: "ignore",
      timeout: 60_000,
    },
  );
}

async function recordLecture(page: Page) {
  await signIn(page, ADMIN_EMAIL, ADMIN_PASSWORD);
  const headers = { Authorization: `Bearer ${await accessToken(page)}` };
  const created = await page.request.post(`${API_URL}/api/v1/courses`, {
    headers,
    data: { title: `Transcript course ${Date.now()}` },
  });
  expect(created.status()).toBe(201);
  const course = (await created.json()) as { id: string; join_code: string };
  const lecture = await page.request.post(`${API_URL}/api/v1/courses/${course.id}/lectures`, {
    headers,
    data: {
      title: "Reviewed vector spaces",
      source_language: "en",
      scheduled_start: "2030-01-07T09:00:00Z",
    },
  });
  expect(lecture.status()).toBe(201);
  const lectureId = ((await lecture.json()) as { id: string }).id;

  await page.goto(`/lectures/${lectureId}/record`);
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Start recording", exact: true }).click();
  await expect(
    page
      .getByRole("region", { name: "Transcript so far" })
      .getByRole("listitem")
      .filter({ hasText: "A vector space has a basis." }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Stop recording", exact: true }).click();
  await expect(page.getByText("Recording safe", { exact: true })).toBeVisible();
  return { course, lectureId, headers };
}

async function enrolledStudent(browser: Browser, joinCode: string) {
  const context = await browser.newContext();
  const page = await context.newPage();
  const email = process.env.E2E_STUDENT_EMAIL;
  const password = process.env.E2E_STUDENT_PASSWORD;
  if (email && password) await signIn(page, email, password);
  else await signUpAndVerify(page, uniqueEmail("transcript-student"), "correct horse battery");
  const headers = { Authorization: `Bearer ${await accessToken(page)}` };
  const joined = await page.request.post(`${API_URL}/api/v1/courses/join`, {
    headers,
    data: { code: joinCode },
  });
  expect(joined.ok()).toBeTruthy();
  return { context, page, headers };
}

test("teachers review, correct and publish the final transcript; students read it after", async ({
  page: teacher,
  browser,
}) => {
  test.skip(!ADMIN_PASSWORD, "E2E_ADMIN_PASSWORD is not set (seed the admin first)");
  test.setTimeout(120_000);
  const { course, lectureId } = await recordLecture(teacher);
  const student = await enrolledStudent(browser, course.join_code);
  try {
    const hidden = await student.page.request.get(
      `${API_URL}/api/v1/lectures/${lectureId}/transcript`,
      { headers: student.headers },
    );
    expect(hidden.status()).toBe(404);

    runJobs();

    await teacher.goto(`/lectures/${lectureId}`);
    await teacher.getByRole("link", { name: "Transcript", exact: true }).click();
    await expect(teacher).toHaveURL(/\/transcript$/, { timeout: 30_000 });
    // The first visit may compile the route in dev mode.
    await expect(teacher.getByText("Final transcript, version 1")).toBeVisible({ timeout: 30_000 });
    await expect(teacher.getByText("Welcome to our recorded lecture.")).toBeVisible();

    // Click-to-play loads the signed recording, which the API serves with seeking.
    await teacher.getByRole("button", { name: "Play the recording from 00:00:01" }).click();
    const src = await teacher
      .getByLabel("Lecture recording")
      .evaluate((element) => (element as HTMLAudioElement).src);
    expect(src).toContain("/api/v1/audio/");
    const audio = await teacher.request.get(src, { headers: { Range: "bytes=0-43" } });
    expect(audio.status()).toBe(206);

    await teacher.getByRole("button", { name: "Edit the line at 00:00:01" }).click();
    const field = teacher.getByLabel("Text of the line at 00:00:01");
    await field.fill("A vector space always has a basis.");
    await teacher.getByRole("button", { name: "Save", exact: true }).click();
    await expect(teacher.getByText("A vector space always has a basis.")).toBeVisible();
    await expect(teacher.getByText("Corrected transcript, version 1")).toBeVisible();

    await teacher.getByRole("button", { name: "Publish", exact: true }).click();
    await expect(teacher.getByRole("button", { name: "Unpublish", exact: true })).toBeVisible();

    await student.page.goto(`/lectures/${lectureId}/transcript`);
    await expect(student.page.getByText("A vector space always has a basis.")).toBeVisible();
    await expect(student.page.getByRole("button", { name: /^Edit/ })).toHaveCount(0);
    await expect(student.page.getByLabel("Lecture recording")).toHaveCount(0);
  } finally {
    await student.context.close();
  }
});

test("teachers publish AI study materials; students read them and study the flashcards", async ({
  page: teacher,
  browser,
}) => {
  test.skip(!ADMIN_PASSWORD, "E2E_ADMIN_PASSWORD is not set (seed the admin first)");
  test.setTimeout(120_000);
  const { course, lectureId } = await recordLecture(teacher);
  const student = await enrolledStudent(browser, course.join_code);
  try {
    runJobs(); // final transcript, translations, then the materials (fake model)

    await teacher.goto(`/lectures/${lectureId}`);
    await teacher.getByRole("link", { name: "Notes and flashcards", exact: true }).click();
    await expect(teacher).toHaveURL(/\/materials$/, { timeout: 30_000 });
    await expect(
      teacher.getByRole("heading", { name: "Part 1: Welcome to our recorded lecture." }),
    ).toBeVisible({ timeout: 30_000 });
    await expect(
      teacher.getByText("AI drafts, checked against the transcript.", { exact: false }),
    ).toBeVisible();
    await teacher.getByRole("button", { name: "Publish", exact: true }).click();
    await expect(teacher.getByRole("button", { name: "Unpublish", exact: true })).toBeVisible();

    await student.page.goto(`/lectures/${lectureId}/materials`);
    await expect(
      student.page.getByRole("heading", { name: "Part 1: Welcome to our recorded lecture." }),
    ).toBeVisible({ timeout: 30_000 });
    await expect(student.page.getByText("A vector space has a basis.").first()).toBeVisible();
    await student.page.getByRole("tab", { name: "Flashcards" }).click();
    await student.page.getByRole("link", { name: "Study the flashcards" }).click();
    await expect(student.page.getByText("Card 1 of 2")).toBeVisible({ timeout: 30_000 });
    await student.page.getByRole("button", { name: "Show the answer" }).click();
    await student.page.getByRole("button", { name: "Good", exact: true }).click();
    await expect(student.page.getByText("Card 2 of 2")).toBeVisible();
    await student.page.getByRole("button", { name: "Show the answer" }).click();
    await student.page.getByRole("button", { name: "Easy", exact: true }).click();
    await expect(student.page.getByText(/Well done: 2 cards reviewed/)).toBeVisible();
  } finally {
    await student.context.close();
  }
});
