// AudioWorklet: mono float input -> 16 kHz PCM16 frames of 1600 samples (100 ms).
// If the AudioContext already runs at 16 kHz (preferred), samples pass through.
// Otherwise a box filter averages each output sample's input window (cheap anti-alias).
// Kept free of imports: module imports inside worklets are not reliable on older Safari.
const TARGET_RATE = 16000;
const FRAME_SAMPLES = 1600;

class PcmCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / TARGET_RATE;
    this.frame = new Int16Array(FRAME_SAMPLES);
    this.filled = 0;
    this.sum = 0;
    this.count = 0;
    this.inputIndex = 0;
    this.nextBoundary = this.ratio;
    this.sumSquares = 0;
  }

  emit(value) {
    const clamped = Math.max(-1, Math.min(1, value));
    this.frame[this.filled++] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
    this.sumSquares += clamped * clamped;
    if (this.filled === FRAME_SAMPLES) {
      const rms = Math.sqrt(this.sumSquares / FRAME_SAMPLES);
      this.port.postMessage({ pcm: this.frame, rms }, [this.frame.buffer]);
      this.frame = new Int16Array(FRAME_SAMPLES);
      this.filled = 0;
      this.sumSquares = 0;
    }
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (!channel) return true;
    if (this.ratio === 1) {
      for (let i = 0; i < channel.length; i++) this.emit(channel[i]);
      return true;
    }
    for (let i = 0; i < channel.length; i++) {
      this.sum += channel[i];
      this.count++;
      this.inputIndex++;
      while (this.inputIndex >= this.nextBoundary) {
        this.emit(this.count ? this.sum / this.count : 0);
        this.sum = 0;
        this.count = 0;
        this.nextBoundary += this.ratio;
      }
    }
    return true;
  }
}

registerProcessor("pcm-capture", PcmCaptureProcessor);
