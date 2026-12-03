import { describe, expect, it } from "vitest";

import { CaptureGapDetector } from "../static/gap-detector.js";

describe("CaptureGapDetector", () => {
  it("reports nothing while frames arrive in real time with jitter", () => {
    const detector = new CaptureGapDetector(100, 400);
    const times = [100, 210, 290, 420, 500, 600, 750, 800];

    expect(times.map((t) => detector.onFrame(t)).filter(Boolean)).toEqual([]);
  });

  it("reports the length of a pause in capture", () => {
    const detector = new CaptureGapDetector(100, 400);
    detector.onFrame(100);
    detector.onFrame(200);

    const gap = detector.onFrame(5300); // 5 s of wall time, 100 ms of audio

    expect(gap.duration_ms).toBe(5000);
    expect(detector.onFrame(5400)).toBeNull(); // no repeat after resuming
  });
});
