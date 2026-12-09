import type { ApiClient } from "@lecture-assistant/api-client";

import { ApiError } from "./courses";

/** The API stores audio as 16 kHz mono PCM16, in 30-second pieces (ADR 0030). */
export const SAMPLE_RATE = 16_000;
export const CHUNK_SAMPLES = SAMPLE_RATE * 30;
export const MAX_FILE_BYTES = 1024 * 1024 * 1024;
const TRIES = 4;

/** Decode an audio or video file the browser can play, then mix it down to 16 kHz mono
 * 16-bit samples. Throws if the browser cannot decode the format. */
export async function decodeToPcm16(file: Blob): Promise<Int16Array> {
  const data = await file.arrayBuffer();
  const context = new AudioContext();
  let decoded: AudioBuffer;
  try {
    decoded = await context.decodeAudioData(data);
  } finally {
    void context.close();
  }
  const length = Math.max(1, Math.ceil(decoded.duration * SAMPLE_RATE));
  const offline = new OfflineAudioContext(1, length, SAMPLE_RATE);
  const source = offline.createBufferSource();
  source.buffer = decoded;
  source.connect(offline.destination);
  source.start();
  const mixed = await offline.startRendering();
  return toPcm16(mixed.getChannelData(0));
}

export function toPcm16(samples: Float32Array): Int16Array {
  const out = new Int16Array(samples.length);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i] ?? 0));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out;
}

export function chunkCount(pcm: Int16Array): number {
  return Math.max(1, Math.ceil(pcm.length / CHUNK_SAMPLES));
}

export interface UploadProgress {
  sent: number;
  total: number;
}

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** Upload decoded audio and queue its transcript. Resumes an unfinished upload of the
 * same lecture: pieces the server already has are skipped. Each piece is retried with
 * a growing pause; a 4xx answer is not retried. */
export async function uploadRecording(
  client: ApiClient,
  lectureId: string,
  pcm: Int16Array,
  onProgress: (progress: UploadProgress) => void,
  { pause = 1000 }: { pause?: number } = {},
): Promise<void> {
  const path = { lecture_id: lectureId };
  const started = await client.POST("/api/v1/lectures/{lecture_id}/uploads", {
    params: { path },
    body: { consent_confirmed: true },
  });
  if (!started.data) throw new ApiError(started.response.status, started.error);
  const sessionId = started.data.session_id;
  const total = chunkCount(pcm);
  const have = new Set(started.data.received);
  let sent = [...have].filter((index) => index < total).length;
  onProgress({ sent, total });

  for (let index = 0; index < total; index++) {
    if (have.has(index)) continue;
    const piece = pcm.slice(index * CHUNK_SAMPLES, (index + 1) * CHUNK_SAMPLES);
    for (let attempt = 1; ; attempt++) {
      try {
        const result = await client.PUT(
          "/api/v1/lectures/{lecture_id}/uploads/{session_id}/chunks/{index}",
          {
            params: { path: { ...path, session_id: sessionId, index } },
            body: piece.buffer as unknown as string,
            bodySerializer: (body: unknown) => body as BodyInit,
            headers: { "content-type": "application/octet-stream" },
          },
        );
        if (result.response.ok) break;
        if (result.response.status < 500 || attempt >= TRIES) {
          throw new ApiError(result.response.status, result.error);
        }
      } catch (caught) {
        if (caught instanceof ApiError || attempt >= TRIES) throw caught;
      }
      await wait(pause * attempt);
    }
    sent += 1;
    onProgress({ sent, total });
  }

  const done = await client.POST("/api/v1/lectures/{lecture_id}/uploads/{session_id}/complete", {
    params: { path: { ...path, session_id: sessionId } },
    body: { chunks: total },
  });
  if (!done.data) throw new ApiError(done.response.status, done.error);
}
