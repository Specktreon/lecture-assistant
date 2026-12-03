// Detects capture gaps: time passing on the wall clock while no audio is captured
// (screen locked, Safari backgrounded, phone call). Each frame is 100 ms of audio; if
// the wall clock runs ahead of captured audio by more than `thresholdMs` since the last
// frame, the difference is a gap.
export class CaptureGapDetector {
  constructor(frameMs = 100, thresholdMs = 400) {
    this.frameMs = frameMs;
    this.thresholdMs = thresholdMs;
    this.startedAt = null;
    this.audioMs = 0;
    this.lastDrift = 0;
  }

  /** Call once per captured frame. Returns a gap {duration_ms, ended_at_ms} or null. */
  onFrame(nowMs) {
    if (this.startedAt === null) {
      this.startedAt = nowMs - this.frameMs;
    }
    this.audioMs += this.frameMs;
    const drift = nowMs - this.startedAt - this.audioMs;
    const jump = drift - this.lastDrift;
    this.lastDrift = drift;
    if (jump > this.thresholdMs) {
      return { duration_ms: Math.round(jump), ended_at_ms: Math.round(nowMs) };
    }
    return null;
  }
}
