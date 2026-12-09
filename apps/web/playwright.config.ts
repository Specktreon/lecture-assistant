import { defineConfig, devices } from "@playwright/test";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

/**
 * End-to-end journeys against the real stack: local Supabase (Auth + Mailpit), the api
 * process, recorder ingest and web app. Start Supabase and Redis first; Playwright
 * starts the remaining processes. Recording uses synthetic audio and ReplayASR.
 */
const API_URL = process.env.E2E_API_URL ?? "http://localhost:8000";
const API_PORT = new URL(API_URL).port || "8000";
const WEB_URL = "http://localhost:3000"; // must match APP_BASE_URL and the Supabase redirect list
const INGEST_URL = process.env.E2E_INGEST_URL ?? "ws://localhost:8001";
const INGEST_PORT = new URL(INGEST_URL).port || "8001";
// Test workers load this file again: reuse the main process's directory.
const recordingDir =
  process.env.E2E_RECORDING_DIR ?? mkdtempSync(join(tmpdir(), "lecture-recorder-e2e-"));
process.env.E2E_RECORDING_DIR = recordingDir;
const recordingScript = fileURLToPath(
  new URL("./e2e/fixtures/recording-script.json", import.meta.url),
);

// Chromium reads this microphone fixture in real time. Generate it here so no large
// binary recording needs to be committed, and no real microphone is ever requested.
const samples = 16_000 * 30;
const audio = Buffer.alloc(44 + samples * 2);
audio.write("RIFF", 0);
audio.writeUInt32LE(audio.length - 8, 4);
audio.write("WAVEfmt ", 8);
audio.writeUInt32LE(16, 16);
audio.writeUInt16LE(1, 20);
audio.writeUInt16LE(1, 22);
audio.writeUInt32LE(16_000, 24);
audio.writeUInt32LE(32_000, 28);
audio.writeUInt16LE(2, 32);
audio.writeUInt16LE(16, 34);
audio.write("data", 36);
audio.writeUInt32LE(samples * 2, 40);
for (let i = 0; i < samples; i++) {
  audio.writeInt16LE(Math.round(5_000 * Math.sin((2 * Math.PI * 220 * i) / 16_000)), 44 + i * 2);
}
const microphoneFile = join(recordingDir, "microphone.wav");
writeFileSync(microphoneFile, audio);

// Shared by ingest (writes), api (plays) and the job runner the tests start (reads).
const audioStoreDir = join(recordingDir, "audio");
process.env.E2E_AUDIO_STORE_DIR = audioStoreDir;
process.env.E2E_RECORDING_SCRIPT = recordingScript;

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
        launchOptions: {
          args: [
            "--use-fake-ui-for-media-stream",
            "--use-fake-device-for-media-stream",
            `--use-file-for-fake-audio-capture=${microphoneFile}`,
          ],
        },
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
      env: { INGEST_PUBLIC_URL: INGEST_URL, AUDIO_STORE_DIR: audioStoreDir },
    },
    {
      command: `uv --directory ../api run --no-sync uvicorn lecture_assistant.entrypoints.ingest:create_app --factory --port ${INGEST_PORT} --no-access-log`,
      url: `${INGEST_URL.replace(/^ws/, "http")}/healthz`,
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
      stdout: "pipe",
      env: {
        ASR_PROVIDER: "replay",
        ASR_REPLAY_SCRIPT: recordingScript,
        INGEST_SPOOL_DIR: join(recordingDir, "spool"),
        AUDIO_STORE_DIR: audioStoreDir,
      },
    },
    {
      command: process.env.CI ? "pnpm start" : "pnpm dev",
      url: WEB_URL,
      // The content security policy allows the ingest the recorder connects to.
      env: { INGEST_PUBLIC_URL: INGEST_URL },
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
  ],
});
