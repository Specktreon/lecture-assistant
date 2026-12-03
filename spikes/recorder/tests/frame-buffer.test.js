import { describe, expect, it } from "vitest";

import { FrameBuffer, MemoryStore } from "../static/frame-buffer.js";
import { encodeFrame, frameSeq } from "../static/protocol.js";

const frame = (seq) => encodeFrame(seq, new Int16Array(4));

describe("FrameBuffer", () => {
  it("keeps frames until acked and resends the rest in order", async () => {
    const buffer = new FrameBuffer(new MemoryStore());
    for (const seq of [3, 0, 2, 1, 4]) await buffer.put(seq, frame(seq));

    await buffer.ack(1);

    expect(await buffer.count()).toBe(3);
    expect((await buffer.pendingFrom(2)).map(frameSeq)).toEqual([2, 3, 4]);
  });

  it("ignores acks that go backwards", async () => {
    const buffer = new FrameBuffer(new MemoryStore());
    await buffer.put(5, frame(5));
    await buffer.ack(6);
    await buffer.ack(2);

    expect(buffer.highestAcked).toBe(6);
  });

  it("pendingFrom skips frames the server already has", async () => {
    const buffer = new FrameBuffer(new MemoryStore());
    for (let seq = 0; seq < 10; seq++) await buffer.put(seq, frame(seq));

    expect((await buffer.pendingFrom(7)).map(frameSeq)).toEqual([7, 8, 9]);
  });
});
