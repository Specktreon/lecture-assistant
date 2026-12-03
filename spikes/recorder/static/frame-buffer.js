// Frames the server has not acknowledged yet. Survives network loss (IndexedDB in the
// browser, MemoryStore in tests). Frames are deleted once the server acks them.

export class MemoryStore {
  constructor() {
    /** @type {Map<number, ArrayBuffer>} */
    this.frames = new Map();
  }
  async put(seq, frame) {
    this.frames.set(seq, frame);
  }
  async deleteUpTo(seq) {
    for (const key of [...this.frames.keys()]) if (key <= seq) this.frames.delete(key);
  }
  async getFrom(seq) {
    return [...this.frames.entries()]
      .filter(([key]) => key >= seq)
      .sort(([a], [b]) => a - b)
      .map(([, frame]) => frame);
  }
  async count() {
    return this.frames.size;
  }
  async clear() {
    this.frames.clear();
  }
}

export class FrameBuffer {
  /** @param {MemoryStore} store any object with the MemoryStore methods */
  constructor(store) {
    this.store = store;
    this.highestAcked = -1;
  }
  put(seq, frame) {
    return this.store.put(seq, frame);
  }
  async ack(seq) {
    if (seq <= this.highestAcked) return;
    this.highestAcked = seq;
    await this.store.deleteUpTo(seq);
  }
  /** Frames to resend after the server said it expects `nextSeq` next. */
  pendingFrom(nextSeq) {
    return this.store.getFrom(nextSeq);
  }
  count() {
    return this.store.count();
  }
  clear() {
    return this.store.clear();
  }
}
