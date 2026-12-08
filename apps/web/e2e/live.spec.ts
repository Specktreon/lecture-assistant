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

async function prepareLecture(page: Page) {
  await signIn(page, ADMIN_EMAIL, ADMIN_PASSWORD);
  const headers = { Authorization: `Bearer ${await accessToken(page)}` };
  const created = await page.request.post(`${API_URL}/api/v1/courses`, {
    headers,
    data: { title: `Live course ${Date.now()}` },
  });
  expect(created.status()).toBe(201);
  const course = (await created.json()) as { id: string; join_code: string };
  const lecture = await page.request.post(`${API_URL}/api/v1/courses/${course.id}/lectures`, {
    headers,
    data: {
      title: "Live vector spaces",
      source_language: "en",
      scheduled_start: "2030-01-07T09:00:00Z",
    },
  });
  expect(lecture.status()).toBe(201);
  return { course, lectureId: ((await lecture.json()) as { id: string }).id, headers };
}

async function studentPage(browser: Browser) {
  const context = await browser.newContext();
  const page = await context.newPage();
  // Optional disposable preseeded account lets local recording-only runs use the
  // existing fake auth adapter. CI exercises the real Supabase registration flow.
  const email = process.env.E2E_STUDENT_EMAIL;
  const password = process.env.E2E_STUDENT_PASSWORD;
  if (email && password) await signIn(page, email, password);
  else await signUpAndVerify(page, uniqueEmail("live-student"), "correct horse battery");
  return { context, page, headers: { Authorization: `Bearer ${await accessToken(page)}` } };
}

test("enrolled students follow recording, reconnect without duplicate lines, and see pause and end", async ({
  page: teacher,
  browser,
}) => {
  test.skip(!ADMIN_PASSWORD, "E2E_ADMIN_PASSWORD is not set (seed the admin first)");
  const { course, lectureId } = await prepareLecture(teacher);
  const student = await studentPage(browser);
  try {
    const outsider = await student.page.request.get(
      `${API_URL}/api/v1/lectures/${lectureId}/live`,
      {
        headers: student.headers,
      },
    );
    expect(outsider.status()).toBe(404);
    const joined = await student.page.request.post(`${API_URL}/api/v1/courses/join`, {
      headers: student.headers,
      data: { code: course.join_code },
    });
    expect(joined.ok()).toBeTruthy();
    await student.page.goto(`/lectures/${lectureId}`);
    await student.page.getByRole("link", { name: "Watch live", exact: true }).click();
    await expect(student.page.getByRole("heading", { name: "Live transcript" })).toBeVisible();
    await expect(
      student.page.getByText("Waiting for the teacher to start recording."),
    ).toBeVisible();
    // Read in Arabic: the fake translator tags each sentence with its language (ADR 0025).
    await student.page.getByLabel("Read in").selectOption("ar");
    await expect(student.page.getByText("Connected to the live lecture.")).toBeVisible();

    await teacher.goto(`/lectures/${lectureId}/record`);
    await teacher.getByRole("checkbox").check();
    await teacher.getByRole("button", { name: "Start recording", exact: true }).click();
    const transcript = student.page.getByRole("region", { name: "Live transcript" });
    const first = transcript
      .getByRole("listitem")
      .filter({ hasText: "Welcome to our recorded lecture." });
    await expect(first).toHaveCount(1);
    await expect(student.page.getByText("The lecture is live.", { exact: true })).toBeVisible();
    const arabic = student.page.getByText("[ar] Welcome to our recorded lecture.");
    await expect(arabic).toBeVisible();
    await expect(arabic).toHaveAttribute("dir", "rtl");
    await student.context.setOffline(true);
    try {
      await expect(
        teacher
          .getByRole("region", { name: "Transcript so far" })
          .getByRole("listitem")
          .filter({ hasText: "A vector space has a basis." }),
      ).toBeVisible();
    } finally {
      await student.context.setOffline(false);
    }
    const second = transcript
      .getByRole("listitem")
      .filter({ hasText: "A vector space has a basis." });
    await expect(second).toHaveCount(1);
    await expect(first).toHaveCount(1);

    await teacher.getByRole("button", { name: "Pause", exact: true }).click();
    await expect(
      student.page.getByText("The teacher paused recording.", { exact: true }),
    ).toBeVisible();
    await teacher.getByRole("button", { name: "Resume", exact: true }).click();
    await expect(student.page.getByText("The lecture is live.", { exact: true })).toBeVisible();
    await teacher.getByRole("button", { name: "Stop recording", exact: true }).click();
    await expect(teacher.getByText("Recording safe", { exact: true })).toBeVisible();
    await expect(student.page.getByText("The recording has ended.", { exact: true })).toBeVisible();
    await expect(second).toHaveCount(1);
    await expect(first).toHaveCount(1);
  } finally {
    await student.context.close();
  }
});

test("removing enrollment revokes an already-open live stream", async ({
  page: teacher,
  browser,
}) => {
  test.skip(!ADMIN_PASSWORD, "E2E_ADMIN_PASSWORD is not set (seed the admin first)");
  const { course, lectureId, headers } = await prepareLecture(teacher);
  const student = await studentPage(browser);
  try {
    const joined = await student.page.request.post(`${API_URL}/api/v1/courses/join`, {
      headers: student.headers,
      data: { code: course.join_code },
    });
    expect(joined.ok()).toBeTruthy();
    const profile = await student.page.request.get(`${API_URL}/api/v1/me`, {
      headers: student.headers,
    });
    const studentId = ((await profile.json()) as { id: string }).id;
    await student.page.goto(`/lectures/${lectureId}/live`);
    await expect(
      student.page.getByText("Connected to the live lecture.", { exact: true }),
    ).toBeVisible();
    const removed = await teacher.request.delete(
      `${API_URL}/api/v1/courses/${course.id}/students/${studentId}`,
      { headers },
    );
    expect(removed.ok()).toBeTruthy();
    await expect(
      student.page.getByText("Access to this live lecture is no longer available.", {
        exact: true,
      }),
    ).toBeVisible({ timeout: 25_000 });
  } finally {
    await student.context.close();
  }
});
