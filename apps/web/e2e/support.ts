import { expect, type APIRequestContext, type Page } from "@playwright/test";

export const API_URL = process.env.E2E_API_URL ?? "http://localhost:8000";
const MAILPIT_URL = process.env.E2E_MAILPIT_URL ?? "http://127.0.0.1:54324";

export const ADMIN_EMAIL = process.env.E2E_ADMIN_EMAIL ?? "admin@example.com";
export const ADMIN_PASSWORD = process.env.E2E_ADMIN_PASSWORD ?? "";

/** A fresh address per run, so journeys can rerun against the same database. */
export function uniqueEmail(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.floor(Math.random() * 1e6)}@example.com`;
}

interface MailSummary {
  ID: string;
}

/**
 * Wait for the newest email to `to` in Mailpit and return the Supabase link in it
 * (verification, reset or invitation). Supabase sends HTML only.
 */
export async function emailLink(request: APIRequestContext, to: string): Promise<string> {
  let id: string | undefined;
  await expect
    .poll(
      async () => {
        const res = await request.get(`${MAILPIT_URL}/api/v1/search`, {
          params: { query: `to:"${to}"` },
        });
        const body = (await res.json()) as { messages: MailSummary[] };
        id = body.messages[0]?.ID;
        return id;
      },
      { timeout: 30_000, message: `email to ${to}` },
    )
    .toBeTruthy();
  const res = await request.get(`${MAILPIT_URL}/api/v1/message/${id}`);
  const message = (await res.json()) as { HTML: string; Text: string };
  const match = /href="([^"]*\/auth\/v1\/verify[^"]*)"/.exec(message.HTML);
  if (!match?.[1]) throw new Error("no verification link in the email");
  return match[1].replaceAll("&amp;", "&");
}

export async function signIn(page: Page, email: string, password: string) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: /^Welcome/ })).toBeVisible();
}

export async function accessToken(page: Page): Promise<string> {
  const raw = await page.evaluate(() => localStorage.getItem("lecture-assistant.session"));
  if (!raw) throw new Error("not signed in");
  return (JSON.parse(raw) as { accessToken: string }).accessToken;
}

export async function signUpAndVerify(page: Page, email: string, password: string) {
  await page.goto("/signup");
  await page.getByLabel("Full name").fill("Sam Student");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();

  await page.goto(await emailLink(page.request, email));
  await expect(page.getByRole("heading", { name: "Welcome, Sam Student" })).toBeVisible();
}
