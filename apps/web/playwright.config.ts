import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end journeys against the real stack: local Supabase (Auth + Mailpit), the api
 * process and the web app. Start Supabase and Redis first (`make dev` or the CI job);
 * Playwright starts the api and web servers if they are not running.
 */
const API_URL = process.env.E2E_API_URL ?? "http://localhost:8000";
const API_PORT = new URL(API_URL).port || "8000";
const WEB_URL = "http://localhost:3000"; // must match APP_BASE_URL and the Supabase redirect list

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1, // journeys share one database and the auth rate limit
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  timeout: 60_000,
  use: {
    baseURL: WEB_URL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        // e.g. "msedge" on Windows machines that block Playwright's downloaded browser.
        ...(process.env.E2E_BROWSER_CHANNEL ? { channel: process.env.E2E_BROWSER_CHANNEL } : {}),
      },
    },
  ],
  webServer: [
    {
      command: `uv --directory ../api run --no-sync uvicorn lecture_assistant.entrypoints.api:create_app --factory --port ${API_PORT}`,
      url: `${API_URL}/healthz`,
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
      stdout: "pipe",
    },
    {
      command: process.env.CI ? "pnpm start" : "pnpm dev",
      url: WEB_URL,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
  ],
});
