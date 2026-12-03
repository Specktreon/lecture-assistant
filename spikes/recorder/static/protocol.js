// Wire format of one audio frame: 4-byte big-endian sequence number + PCM16 LE mono 16 kHz.
export const SAMPLE_RATE = 16000;
export const FRAME_MS = 100;
export const FRAME_SAMPLES = (SAMPLE_RATE * FRAME_MS) / 1000; // 1600

/** @param {number} seq @param {Int16Array} pcm @returns {ArrayBuffer} */
export function encodeFrame(seq, pcm) {
  const out = new ArrayBuffer(4 + pcm.length * 2);
  const view = new DataView(out);
  view.setUint32(0, seq, false);
  for (let i = 0; i < pcm.length; i++) view.setInt16(4 + i * 2, pcm[i], true);
  return out;
}

/** @param {ArrayBuffer} frame @returns {number} */
export function frameSeq(frame) {
  return new DataView(frame).getUint32(0, false);
}
