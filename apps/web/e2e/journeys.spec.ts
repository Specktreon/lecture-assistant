import { expect, test } from "@playwright/test";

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

test("a student signs up, verifies the email and reaches the dashboard", async ({ page }) => {
  const email = uniqueEmail("student");

  // Signing in before verification is refused with a clear message.
  await page.goto("/signup");
  await page.getByLabel("Full name").fill("Sam Student");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  // Not getByRole("alert"): Next.js adds an empty route announcer with that role.
  await expect(page.getByText("Verify your email address first")).toBeVisible();

  // The link in the email signs the student in.
  await page.goto(await emailLink(page.request, email));
  await expect(page.getByRole("heading", { name: "Welcome, Sam Student" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "My courses" })).toBeVisible();
  expect(page.url()).not.toContain("access_token");

  // A fresh sign-in works too.
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await signIn(page, email, PASSWORD);
});

test("an admin invites a teacher and the teacher activates the account", async ({ page }) => {
  test.skip(!ADMIN_PASSWORD, "E2E_ADMIN_PASSWORD is not set (seed the admin first)");
  const email = uniqueEmail("teacher");

  await signIn(page, ADMIN_EMAIL, ADMIN_PASSWORD);
  await page.goto("/admin/users");
  const invite = page.getByRole("region", { name: "Invite a teacher or admin" });
  await invite.getByLabel("Email").fill(email);
  await invite.getByLabel("Role").selectOption("teacher");
  await invite.getByRole("button", { name: "Send invitation" }).click();
  await expect(page.getByText(`Invitation sent to ${email}.`)).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);

  await page.goto(await emailLink(page.request, email));
  await expect(page.getByRole("heading", { name: "Activate your account" })).toBeVisible();
  await page.getByLabel("Full name").fill("Tess Teacher");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Activate account" }).click();
  await expect(page.getByRole("heading", { name: "Welcome, Tess Teacher" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Teaching" })).toBeVisible();
  // Invited staff do not get the student role.
  await expect(page.getByRole("heading", { name: "My courses" })).toHaveCount(0);

  // The admin sees the activation in the audit log.
  await page.getByRole("button", { name: "Sign out" }).click();
  await signIn(page, ADMIN_EMAIL, ADMIN_PASSWORD);
  await page.goto("/admin/audit-log");
  await expect(page.getByRole("cell", { name: "invitation.accepted" }).first()).toBeVisible();
});

test("a student cannot reach admin pages or admin endpoints", async ({ page }) => {
  await signUpAndVerify(page, uniqueEmail("nosy"), PASSWORD);

  await page.goto("/admin/users");
  await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Users" })).toHaveCount(0);

  const token = await accessToken(page);
  const headers = { Authorization: `Bearer ${token}` };
  for (const path of [
    "/api/v1/admin/users",
    "/api/v1/admin/invitations",
    "/api/v1/admin/audit-log",
  ]) {
    const res = await page.request.get(`${API_URL}${path}`, { headers });
    expect(res.status(), path).toBe(403);
  }
  const invite = await page.request.post(`${API_URL}/api/v1/admin/invitations`, {
    headers,
    data: { email: uniqueEmail("x"), role: "admin" },
  });
  expect(invite.status()).toBe(403);
});
