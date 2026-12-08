import { describe, expect, it } from "vitest";

import { FRAME_BYTES, FRAME_SAMPLES, FrameAssembler, captureDeficit, frameLevel } from "./pcm";

function samples(frames: Uint8Array[]) {
  return frames.flatMap((frame) => {
    const view = new DataView(frame.buffer, frame.byteOffset, frame.byteLength);
    return Array.from({ length: FRAME_SAMPLES }, (_, index) => view.getInt16(index * 2, true));
  });
}

describe("PCM framing", () => {
  it("emits complete 100ms frames with clipped little-endian PCM16", () => {
    const assembler = new FrameAssembler(16_000);
    const input = new Float32Array(FRAME_SAMPLES).fill(0.25);
    input.set([-2, -1, 0, 1, 2]);
    const frames = assembler.push(input);
    expect(frames).toHaveLength(1);
    expect(frames[0]).toHaveLength(FRAME_BYTES);
    expect(samples(frames).slice(0, 5)).toEqual([-32768, -32768, 0, 32767, 32767]);
    expect([...frames[0]!.slice(0, 4)]).toEqual([0, 128, 0, 128]);
    expect(assembler.flush()).toEqual([]);
  });

  it.each([16_000, 44_100, 48_000])(
    "preserves resampling position across arbitrary input blocks at %sHz",
    (rate) => {
      const input = Float32Array.from({ length: rate }, (_, index) => (index % 800) / 800 - 0.5);
      const full = new FrameAssembler(rate);
      const expected = samples([...full.push(input), ...full.flush()]);
      const blocked = new FrameAssembler(rate);
      const frames: Uint8Array[] = [];
      for (let offset = 0; offset < input.length; offset += 128) {
        frames.push(...blocked.push(input.subarray(offset, offset + 128)));
      }
      frames.push(...blocked.flush());
      const actual = samples(frames);
      expect(frames).toHaveLength(10);
      expect(actual).toHaveLength(expected.length);
      expect(actual.every((sample, index) => Math.abs(sample - expected[index]!) <= 1)).toBe(true);
    },
  );

  it("pads the final partial frame and resets between capture intervals", () => {
    const assembler = new FrameAssembler(16_000);
    expect(assembler.push(Float32Array.of(0.5, 0.5, 0.5))).toEqual([]);
    const tail = assembler.flush();
    expect(samples(tail).slice(0, 5)).toEqual([16384, 16384, 16384, 0, 0]);
    expect(assembler.flush()).toEqual([]);
    const next = assembler.push(new Float32Array(FRAME_SAMPLES));
    expect(next).toHaveLength(1);
    expect(samples(next).every((sample) => sample === 0)).toBe(true);
  });

  it.each([0, -1, Number.NaN, Number.POSITIVE_INFINITY])(
    "rejects invalid sample rate %s",
    (rate) => {
      expect(() => new FrameAssembler(rate)).toThrow(RangeError);
    },
  );

  it("measures silence and loud audio without exceeding the meter range", () => {
    expect(frameLevel(new Uint8Array(FRAME_BYTES))).toBe(0);
    const assembler = new FrameAssembler(16_000);
    expect(frameLevel(assembler.push(new Float32Array(FRAME_SAMPLES).fill(-1))[0]!)).toBe(1);
  });

  it("reports only capture deficits beyond the one-second slack", () => {
    expect(captureDeficit(10_000, 100)).toBe(0);
    expect(captureDeficit(10_000, 90)).toBe(0);
    expect(captureDeficit(10_000, 75)).toBe(2500);
    expect(captureDeficit(100, 2)).toBe(0);
  });
});
