import { execFileSync } from "node:child_process";

import { expect, test } from "@playwright/test";

import { ADMIN_EMAIL, ADMIN_PASSWORD, signIn, signUpAndVerify, uniqueEmail } from "./support";

/** Rebuild today's rollups now, as the worker does every hour (ADR 0028). */
function runRollups() {
  execFileSync(
    "uv",
    ["--directory", "../api", "run", "--no-sync", "python", "-m", "lecture_assistant.analytics"],
    { env: process.env, stdio: "ignore", timeout: 60_000 },
  );
}

test("students see their activity and delete their account; admins see platform figures", async ({
  page: admin,
  browser,
}) => {
  test.skip(!ADMIN_PASSWORD, "E2E_ADMIN_PASSWORD is not set (seed the admin first)");
  const context = await browser.newContext();
  const student = await context.newPage();
  try {
    await signUpAndVerify(student, uniqueEmail("activity"), "correct horse battery");
    await student.getByRole("link", { name: "My activity" }).click();
    await expect(student.getByRole("heading", { name: "My activity" })).toBeVisible({
      timeout: 30_000,
    });
    await expect(student.getByText("Minutes watched live", { exact: true })).toBeVisible();
    await expect(student.getByRole("button", { name: "Download my data" })).toBeVisible();

    runRollups();

    await signIn(admin, ADMIN_EMAIL, ADMIN_PASSWORD);
    await admin.getByRole("link", { name: "Analytics" }).click();
    await expect(admin.getByRole("heading", { name: "Analytics" })).toBeVisible({
      timeout: 30_000,
    });
    await expect(admin.getByText("Active users, 7 days")).toBeVisible();
    await expect(admin.getByText(/Figures updated/)).toBeVisible();
    await expect(admin.getByRole("figure", { name: "New registrations" })).toBeVisible();
    await admin.getByLabel("Period").selectOption("7");
    await expect(admin.getByText("Registered users")).toBeVisible();

    // GDPR: the student deletes the account and can no longer sign in.
    await student.getByRole("link", { name: "Settings" }).click();
    await student.getByRole("button", { name: "Delete my account…" }).click();
    await student.getByLabel("Password").fill("correct horse battery");
    await student.getByRole("button", { name: "Delete my account permanently" }).click();
    await expect(
      student.getByText("Your account and personal data have been deleted."),
    ).toBeVisible({
      timeout: 30_000,
    });
  } finally {
    await context.close();
  }
});
