import { afterEach, describe, expect, it, vi } from "vitest";

import { browserRecorder } from "./runtime";

afterEach(() => vi.unstubAllGlobals());

function audio() {
  const track = Object.assign(new EventTarget(), { stop: vi.fn() });
  const stream = { getTracks: () => [track], getAudioTracks: () => [track] };
  const getUserMedia = vi.fn(async () => stream);
  const context = {
    resume: vi.fn(async () => undefined),
    close: vi.fn(async () => undefined),
    sampleRate: 48_000,
    audioWorklet: { addModule: vi.fn(async () => undefined) },
    createMediaStreamSource: vi.fn(() => ({ connect: vi.fn(), disconnect: vi.fn() })),
    createGain: vi.fn(() => ({ gain: { value: 1 }, connect: vi.fn(), disconnect: vi.fn() })),
    destination: {},
  };
  const node = {
    port: { onmessage: null as ((event: { data: Float32Array }) => void) | null },
    connect: vi.fn(),
    disconnect: vi.fn(),
  };
  vi.stubGlobal("navigator", { mediaDevices: { getUserMedia } });
  vi.stubGlobal("AudioContext", function AudioContext() {
    return context;
  });
  vi.stubGlobal("AudioWorkletNode", function AudioWorkletNode() {
    return node;
  });
  return { track, context, node, getUserMedia };
}

describe("browser recorder resources", () => {
  it("connects a muted AudioWorklet graph, forwards samples and track interruptions, then releases it", async () => {
    const app = audio();
    const samples = vi.fn();
    const interruption = vi.fn();
    const microphone = await browserRecorder.microphone(samples, interruption);
    expect(microphone.sampleRate).toBe(48_000);
    expect(app.context.audioWorklet.addModule).toHaveBeenCalledWith("/recorder-worklet.js");
    expect(app.context.createGain.mock.results[0]?.value.gain.value).toBe(0);
    const block = new Float32Array([0.1]);
    app.node.port.onmessage?.({ data: block });
    expect(samples).toHaveBeenCalledWith(block);
    for (const event of ["mute", "unmute", "ended"]) app.track.dispatchEvent(new Event(event));
    expect(interruption.mock.calls.map(([event]) => event)).toEqual(["muted", "unmuted", "ended"]);
    await microphone.stop();
    expect(app.track.stop).toHaveBeenCalledOnce();
    expect(app.context.close).toHaveBeenCalledOnce();
    expect(app.node.port.onmessage).toBeNull();
    app.track.dispatchEvent(new Event("ended"));
    expect(interruption).toHaveBeenCalledTimes(3);
  });

  it("closes microphone tracks and context if worklet setup fails", async () => {
    const app = audio();
    app.context.audioWorklet.addModule.mockRejectedValue(new Error("worklet unavailable"));
    await expect(
      browserRecorder.microphone(
        () => undefined,
        () => undefined,
      ),
    ).rejects.toThrow("worklet unavailable");
    expect(app.track.stop).toHaveBeenCalledOnce();
    expect(app.context.close).toHaveBeenCalledOnce();
  });

  it("reports unsupported capture and wake lock without leaking a media stream", async () => {
    vi.stubGlobal("navigator", {});
    await expect(
      browserRecorder.microphone(
        () => undefined,
        () => undefined,
      ),
    ).rejects.toThrow("microphone-unavailable");
    await expect(browserRecorder.wake()).resolves.toBeNull();
  });
});
