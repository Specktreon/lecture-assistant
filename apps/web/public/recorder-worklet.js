// Copies microphone samples to the page in ~50 ms blocks. Resampling and framing
// happen on the page (src/lib/recorder/pcm.ts), where they are tested.
class RecorderTap extends AudioWorkletProcessor {
  constructor() {
    super();
    this.block = new Float32Array(Math.round(sampleRate / 20));
    this.filled = 0;
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (channel) {
      let offset = 0;
      while (offset < channel.length) {
        const take = Math.min(channel.length - offset, this.block.length - this.filled);
        this.block.set(channel.subarray(offset, offset + take), this.filled);
        this.filled += take;
        offset += take;
        if (this.filled === this.block.length) {
          const length = this.block.length;
          this.port.postMessage(this.block, [this.block.buffer]);
          this.block = new Float32Array(length);
          this.filled = 0;
        }
      }
    }
    return true;
  }
}

registerProcessor("recorder-tap", RecorderTap);
