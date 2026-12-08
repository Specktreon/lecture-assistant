import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

import { describe, expect, it } from "vitest";

describe("microphone audio worklet", () => {
  it("continues producing audio blocks after transferable buffers are detached", () => {
    const blocks: Float32Array[] = [];
    class Processor {
      port = {
        postMessage(block: Float32Array, transfer: ArrayBuffer[]) {
          // Also makes a regression fail promptly instead of spinning in the worklet.
          if (block.length === 0) throw new Error("Worklet emitted an empty block");
          blocks.push(structuredClone(block, { transfer }));
        },
      };
    }
    type Tap = { process(inputs: Float32Array[][]): boolean };
    let TapProcessor!: new () => Tap;
    runInNewContext(readFileSync("public/recorder-worklet.js", "utf8"), {
      AudioWorkletProcessor: Processor,
      sampleRate: 48_000,
      Float32Array,
      registerProcessor: (_name: string, value: new () => Tap) => {
        TapProcessor = value;
      },
    });
    const tap = new TapProcessor();
    expect(tap.process([])).toBe(true);
    for (let quantum = 0; quantum < 100; quantum++) {
      expect(tap.process([[new Float32Array(128).fill(quantum)]])).toBe(true);
    }
    expect(blocks).toHaveLength(5);
    expect(blocks.every((block) => block.length === 2400)).toBe(true);
    expect(blocks.flatMap((block) => [...block])).toEqual(
      Array.from({ length: 12_000 }, (_, sample) => Math.floor(sample / 128)),
    );
  });
});
