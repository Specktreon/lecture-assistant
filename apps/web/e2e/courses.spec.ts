import { expect, test, type Browser, type Page } from "@playwright/test";

import {
  accessToken,
  ADMIN_EMAIL,
  ADMIN_PASSWORD,
  API_URL,
  emailLink,
  signIn,
  signUpAndVerify,
  uniqueEmail,
} from "./support";

const PASSWORD = "correct horse battery";

async function newPage(browser: Browser): Promise<Page> {
  return (await browser.newContext()).newPage();
}

/** Admin invites a teacher; the teacher activates in their own browser. */
async function inviteTeacher(admin: Page, teacher: Page, name: string): Promise<void> {
  const email = uniqueEmail("teacher");
  await admin.goto("/admin/users");
  const invite = admin.getByRole("region", { name: "Invite a teacher or admin" });
  await invite.getByLabel("Email").fill(email);
  await invite.getByLabel("Role").selectOption("teacher");
  await invite.getByRole("button", { name: "Send invitation" }).click();
  await expect(admin.getByText(`Invitation sent to ${email}.`)).toBeVisible();

  await teacher.goto(await emailLink(teacher.request, email));
  await teacher.getByLabel("Full name").fill(name);
  await teacher.getByLabel("Password").fill(PASSWORD);
  await teacher.getByRole("button", { name: "Activate account" }).click();
  await expect(teacher.getByRole("heading", { name: `Welcome, ${name}` })).toBeVisible();
}

test("admin creates a course, the teacher schedules a lecture, a student joins by code", async ({
  browser,
}) => {
  test.skip(!ADMIN_PASSWORD, "E2E_ADMIN_PASSWORD is not set (seed the admin first)");
  const suffix = `${Date.now()}`;
  const courseTitle = `Algèbre ${suffix}`;
  const teacherName = `Tess ${suffix}`;
  const admin = await newPage(browser);
  const teacher = await newPage(browser);
  const student = await newPage(browser);

  await signIn(admin, ADMIN_EMAIL, ADMIN_PASSWORD);
  await inviteTeacher(admin, teacher, teacherName);

  // Admin: create the course and assign the teacher.
  await admin.goto("/admin/courses");
  await admin.getByLabel("Title").fill(courseTitle);
  await admin.getByRole("button", { name: "Create course" }).click();
  const created = admin.getByText(/^Created .* Join code: /);
  await expect(created).toBeVisible();
  const code = /Join code: ([A-Z0-9-]+)\./.exec((await created.textContent()) ?? "")?.[1];
  expect(code).toBeTruthy();
  const row = admin
    .getByRole("listitem")
    .filter({ has: admin.getByRole("link", { name: courseTitle }) });
  await row.getByLabel(`Teacher to assign to ${courseTitle}`).selectOption({ label: teacherName });
  await row.getByRole("button", { name: "Assign" }).click();
  await expect(row.getByText(`${teacherName} · Teacher`)).toBeVisible();

  // Teacher: the course is on the dashboard; schedule a lecture.
  await teacher.goto("/");
  await teacher.getByRole("link", { name: new RegExp(courseTitle) }).click();
  await teacher.getByRole("link", { name: "New lecture" }).click();
  // Wait until the form is ready (languages loaded) so typed values are not lost.
  await expect(teacher.getByLabel("Spoken language")).toContainText("Français");
  await teacher.getByLabel("Title").fill("Espaces vectoriels");
  await teacher.getByLabel("Starts").fill("2030-01-07T09:00");
  await teacher.getByRole("button", { name: "Create lecture" }).click();
  await expect(teacher.getByRole("heading", { name: "Espaces vectoriels" })).toBeVisible();
  const lectureLink = (await teacher.locator("code").textContent()) ?? "";
  expect(lectureLink).toContain("/l/");
  const lecturePath = new URL(lectureLink).pathname;

  // Student: the lecture link alone does not give access.
  const studentEmail = uniqueEmail("student");
  await signUpAndVerify(student, studentEmail, PASSWORD);
  await student.goto(lecturePath);
  await expect(student.getByRole("heading", { name: "Course not found" })).toBeVisible();

  // Joining by code does; the lecture shows up in the course.
  await student.goto("/courses");
  await student.getByLabel("Join code").fill(code ?? "");
  await student.getByRole("button", { name: "Join" }).click();
  await expect(student.getByRole("heading", { name: courseTitle })).toBeVisible();
  await expect(student.getByRole("link", { name: /Espaces vectoriels/ })).toBeVisible();
  await expect(student.getByRole("heading", { name: "Join code" })).toHaveCount(0);

  // After signing out, the lecture link survives the sign-in.
  await student.getByRole("button", { name: "Sign out" }).click();
  await student.goto(lecturePath);
  await expect(student).toHaveURL(/\/login\?next=/);
  await student.getByLabel("Email").fill(studentEmail);
  await student.getByLabel("Password").fill(PASSWORD);
  await student.getByRole("button", { name: "Sign in" }).click();
  await expect(student.getByRole("heading", { name: "Espaces vectoriels" })).toBeVisible();
  await expect(student.getByRole("link", { name: courseTitle })).toBeVisible();

  // The teacher sees the student in the roster.
  await teacher.reload();
  await teacher.getByRole("link", { name: courseTitle }).click();
  await expect(teacher.getByRole("table", { name: "Enrolled students" })).toContainText(
    studentEmail,
  );
});

test("people outside a course get not found, from the interface and the API", async ({
  browser,
}) => {
  test.skip(!ADMIN_PASSWORD, "E2E_ADMIN_PASSWORD is not set (seed the admin first)");
  const admin = await newPage(browser);
  await signIn(admin, ADMIN_EMAIL, ADMIN_PASSWORD);
  const adminHeaders = { Authorization: `Bearer ${await accessToken(admin)}` };
  const created = await admin.request.post(`${API_URL}/api/v1/courses`, {
    headers: adminHeaders,
    data: { title: `Private ${Date.now()}` },
  });
  expect(created.status()).toBe(201);
  const courseId = ((await created.json()) as { id: string }).id;

  const outsider = await newPage(browser);
  await signUpAndVerify(outsider, uniqueEmail("outsider"), PASSWORD);
  await outsider.goto(`/courses/${courseId}`);
  await expect(outsider.getByRole("heading", { name: "Course not found" })).toBeVisible();
  await expect(outsider.getByRole("link", { name: /Join the course/ })).toBeVisible();

  const headers = { Authorization: `Bearer ${await accessToken(outsider)}` };
  for (const path of [`/api/v1/courses/${courseId}`, `/api/v1/courses/${courseId}/lectures`]) {
    const res = await outsider.request.get(`${API_URL}${path}`, { headers });
    expect(res.status(), path).toBe(404);
  }
  const listed = await outsider.request.get(`${API_URL}/api/v1/courses`, { headers });
  expect(((await listed.json()) as { items: unknown[] }).items).toEqual([]);
});
