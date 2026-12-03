import { beforeAll, describe, expect, it } from "vitest";

let Processor;

beforeAll(async () => {
  // Minimal AudioWorkletGlobalScope stand-in.
  globalThis.AudioWorkletProcessor = class {
    constructor() {
      this.port = {
        messages: [],
        postMessage(m) {
          this.messages.push(m);
        },
      };
    }
  };
  globalThis.registerProcessor = (_name, cls) => {
    Processor = cls;
  };
  globalThis.sampleRate = 48000;
  await import("../static/worklet.js");
});

function feed(processor, seconds, rate, value = 0.5) {
  const block = 128;
  for (let i = 0; i < Math.round((seconds * rate) / block); i++) {
    processor.process([[new Float32Array(block).fill(value)]]);
  }
}

describe("pcm-capture worklet", () => {
  it("downsamples 48 kHz to 100 ms frames of 1600 samples", () => {
    globalThis.sampleRate = 48000;
    const p = new Processor();

    feed(p, 1.0, 48000);

    expect(p.port.messages).toHaveLength(10);
    expect(p.port.messages[0].pcm).toHaveLength(1600);
    expect(p.port.messages[0].pcm[0]).toBe(Math.trunc(0.5 * 0x7fff));
    expect(p.port.messages[0].rms).toBeCloseTo(0.5, 3);
  });

  it("passes 16 kHz through unchanged", () => {
    globalThis.sampleRate = 16000;
    const p = new Processor();

    feed(p, 0.2, 16000, -1);

    expect(p.port.messages).toHaveLength(2);
    expect(p.port.messages[0].pcm[0]).toBe(-32768);
  });

  it("handles 44.1 kHz with a fractional ratio", () => {
    globalThis.sampleRate = 44100;
    const p = new Processor();

    feed(p, 2.0, 44100);

    expect(p.port.messages.length).toBeGreaterThanOrEqual(19);
    expect(p.port.messages.length).toBeLessThanOrEqual(20);
  });
});
