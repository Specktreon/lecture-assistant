import { describe, expect, it } from "vitest";

import { encodeFrame, frameSeq, FRAME_SAMPLES } from "../static/protocol.js";

describe("encodeFrame", () => {
  it("writes a big-endian seq header then little-endian PCM16", () => {
    const pcm = new Int16Array([1, -2, 32767]);
    const view = new DataView(encodeFrame(258, pcm));

    expect(view.byteLength).toBe(4 + 6);
    expect(view.getUint32(0, false)).toBe(258);
    expect(view.getInt16(4, true)).toBe(1);
    expect(view.getInt16(6, true)).toBe(-2);
    expect(view.getInt16(8, true)).toBe(32767);
  });

  it("round-trips the sequence number", () => {
    expect(frameSeq(encodeFrame(4_000_000_000, new Int16Array(FRAME_SAMPLES)))).toBe(4_000_000_000);
  });
});
