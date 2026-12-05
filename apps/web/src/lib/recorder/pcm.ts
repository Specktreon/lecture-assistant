/** Microphone samples to the 100 ms, 16 kHz PCM16 frames the ingest expects (ADR 0016). */

export const SAMPLE_RATE = 16_000;
export const FRAME_MS = 100;
export const FRAME_SAMPLES = (SAMPLE_RATE * FRAME_MS) / 1000; // 1600
export const FRAME_BYTES = FRAME_SAMPLES * 2;

/**
 * Collects float samples at the browser's rate, resamples them to 16 kHz (linear
 * interpolation) and cuts them into frames of little-endian PCM16.
 */
export class FrameAssembler {
  private readonly step: number;
  private position = 0; // fractional read position into `pending`
  private pending: number[] = [];
  private frame = new Int16Array(FRAME_SAMPLES);
  private filled = 0;

  constructor(inputRate: number) {
    this.step = inputRate / SAMPLE_RATE;
  }

  push(samples: Float32Array): Uint8Array[] {
    for (const sample of samples) this.pending.push(sample);
    const frames: Uint8Array[] = [];
    while (this.position + 1 < this.pending.length) {
      const index = Math.floor(this.position);
      const fraction = this.position - index;
      const value = this.pending[index] * (1 - fraction) + this.pending[index + 1] * fraction;
      this.frame[this.filled++] = toInt16(value);
      if (this.filled === FRAME_SAMPLES) {
        frames.push(new Uint8Array(this.frame.buffer.slice(0)));
        this.filled = 0;
      }
      this.position += this.step;
    }
    const consumed = Math.floor(this.position);
    this.pending = this.pending.slice(consumed);
    this.position -= consumed;
    return frames;
  }
}

function toInt16(value: number): number {
  const clamped = Math.max(-1, Math.min(1, value));
  return Math.round(clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff);
}

/** Loudness of a frame from 0 to 1, for the level meter (RMS on a log-ish scale). */
export function frameLevel(frame: Uint8Array): number {
  const view = new DataView(frame.buffer, frame.byteOffset, frame.byteLength);
  let sum = 0;
  const count = frame.byteLength / 2;
  for (let i = 0; i < count; i++) {
    const s = view.getInt16(i * 2, true) / 0x8000;
    sum += s * s;
  }
  const rms = Math.sqrt(sum / Math.max(1, count));
  return Math.min(1, Math.sqrt(rms) * 1.6);
}

/**
 * Audio the phone failed to capture: wall-clock time that passed without frames,
 * e.g. when iOS suspended the page. Returns the missing milliseconds beyond a 1 s slack.
 */
export function captureDeficit(elapsedMs: number, framesProduced: number): number {
  const missing = elapsedMs - framesProduced * FRAME_MS;
  return missing > 1_000 ? Math.round(missing) : 0;
}
