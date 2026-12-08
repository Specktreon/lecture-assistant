import { RecorderConnection, type ConnectionOptions } from "@/lib/recorder/connection";
import { IdbFrameStore, type FrameStore } from "@/lib/recorder/frame-store";

export interface Microphone {
  sampleRate: number;
  stop(): Promise<void>;
}

export interface RecorderRuntime {
  store(sessionId: string): FrameStore;
  connection(options: ConnectionOptions): RecorderConnection;
  microphone(
    samples: (block: Float32Array) => void,
    interruption: (event: "muted" | "unmuted" | "ended") => void,
  ): Promise<Microphone>;
  wake(): Promise<{ release(): Promise<void> } | null>;
}

/** Browser resources are injectable so component tests never need a real microphone. */
export const browserRecorder: RecorderRuntime = {
  store: (sessionId) => new IdbFrameStore(sessionId),
  connection: (options) => new RecorderConnection(options),
  async microphone(samples, interruption) {
    if (!navigator.mediaDevices?.getUserMedia || typeof AudioContext === "undefined") {
      throw new Error("microphone-unavailable");
    }
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
    });
    let context: AudioContext | undefined;
    try {
      context = new AudioContext();
      await context.resume();
      await context.audioWorklet.addModule("/recorder-worklet.js");
      const source = context.createMediaStreamSource(stream);
      const worklet = new AudioWorkletNode(context, "recorder-tap");
      const silent = context.createGain();
      silent.gain.value = 0;
      worklet.port.onmessage = (event: MessageEvent<Float32Array>) => samples(event.data);
      source.connect(worklet);
      worklet.connect(silent);
      silent.connect(context.destination);
      const tracks = stream.getAudioTracks();
      const muted = () => interruption("muted");
      const unmuted = () => interruption("unmuted");
      const ended = () => interruption("ended");
      for (const track of tracks) {
        track.addEventListener("mute", muted);
        track.addEventListener("unmute", unmuted);
        track.addEventListener("ended", ended);
      }
      const runningContext = context;
      return {
        sampleRate: context.sampleRate,
        async stop() {
          worklet.port.onmessage = null;
          source.disconnect();
          worklet.disconnect();
          silent.disconnect();
          for (const track of tracks) {
            track.removeEventListener("mute", muted);
            track.removeEventListener("unmute", unmuted);
            track.removeEventListener("ended", ended);
            track.stop();
          }
          await runningContext.close();
        },
      };
    } catch (error) {
      stream.getTracks().forEach((track) => track.stop());
      await context?.close().catch(() => undefined);
      throw error;
    }
  },
  async wake() {
    if (!navigator.wakeLock) return null;
    return navigator.wakeLock.request("screen");
  },
};
