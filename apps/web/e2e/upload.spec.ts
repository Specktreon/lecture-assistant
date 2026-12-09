import { execFileSync } from "node:child_process";

import { expect, test } from "@playwright/test";

import { accessToken, ADMIN_EMAIL, ADMIN_PASSWORD, API_URL, signIn } from "./support";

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

/** A 16 kHz mono PCM16 WAV of a quiet tone, `seconds` long. */
function wav(seconds: number): Buffer {
  const samples = 16_000 * seconds;
  const out = Buffer.alloc(44 + samples * 2);
  out.write("RIFF", 0);
  out.writeUInt32LE(36 + samples * 2, 4);
  out.write("WAVEfmt ", 8);
  out.writeUInt32LE(16, 16);
  out.writeUInt16LE(1, 20);
  out.writeUInt16LE(1, 22);
  out.writeUInt32LE(16_000, 24);
  out.writeUInt32LE(32_000, 28);
  out.writeUInt16LE(2, 32);
  out.writeUInt16LE(16, 34);
  out.write("data", 36);
  out.writeUInt32LE(samples * 2, 40);
  for (let i = 0; i < samples; i++) {
    out.writeInt16LE(Math.round(3000 * Math.sin((2 * Math.PI * 440 * i) / 16_000)), 44 + i * 2);
  }
  return out;
}

/** A one-page PDF whose text is `text` (offsets computed, so pypdf reads it). */
function pdf(text: string): Buffer {
  const stream = `BT /F1 18 Tf 50 700 Td (${text}) Tj ET`;
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R " +
      "/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>",
    `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`,
  ];
  let body = "%PDF-1.4\n";
  const offsets: number[] = [];
  objects.forEach((object, index) => {
    offsets.push(body.length);
    body += `${index + 1} 0 obj\n${object}\nendobj\n`;
  });
  const xref = body.length;
  body += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  body += offsets.map((offset) => `${String(offset).padStart(10, "0")} 00000 n \n`).join("");
  body += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(body, "latin1");
}

test("a teacher uploads slides and a recording and gets a transcript", async ({ page }) => {
  test.setTimeout(120_000);
  await signIn(page, ADMIN_EMAIL, ADMIN_PASSWORD);
  const headers = { Authorization: `Bearer ${await accessToken(page)}` };
  const created = await page.request.post(`${API_URL}/api/v1/courses`, {
    headers,
    data: { title: `Upload course ${Date.now()}` },
  });
  expect(created.status()).toBe(201);
  const course = (await created.json()) as { id: string };
  const lecture = await page.request.post(`${API_URL}/api/v1/courses/${course.id}/lectures`, {
    headers,
    data: {
      title: "Recorded on a phone",
      source_language: "en",
      scheduled_start: "2030-01-07T09:00:00Z",
    },
  });
  expect(lecture.status()).toBe(201);
  const lectureId = ((await lecture.json()) as { id: string }).id;

  await page.goto(`/lectures/${lectureId}`);
  await page.getByLabel("PDF file").setInputFiles({
    name: "slides.pdf",
    mimeType: "application/pdf",
    buffer: pdf("Vector spaces and bases"),
  });
  await page.getByRole("button", { name: "Upload the slides" }).click();
  await expect(page.getByText(/1 page, 1 with text/)).toBeVisible();

  await page.getByRole("link", { name: "Upload a recording" }).click();
  await page.getByLabel("Audio or video file").setInputFiles({
    name: "lecture.wav",
    mimeType: "audio/wav",
    buffer: wav(35),
  });
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  const open = page.getByRole("link", { name: "Open the transcript" });
  await expect(open).toBeVisible({ timeout: 60_000 });

  runJobs();
  await open.click();
  await expect(page.getByText("A vector space has a basis.").first()).toBeVisible();
});
