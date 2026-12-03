// Phone page logic: capture -> frames -> IndexedDB buffer -> WebSocket, with resend,
// wake lock and an event log of everything that can interrupt recording on iOS.
import { encodeFrame, frameSeq, FRAME_MS, SAMPLE_RATE } from "./protocol.js";
import { FrameBuffer } from "./frame-buffer.js";
import { IdbStore } from "./idb-store.js";
import { CaptureGapDetector } from "./gap-detector.js";

const $ = (id) => document.getElementById(id);
const SESSION_KEY = "recorder-spike.session";

const state = {
  sessionId: null,
  seq: 0,
  ws: null,
  ready: false, // hello_ack received on the current socket
  stopping: false,
  finished: false,
  reconnects: 0,
  startedAt: 0,
  stream: null,
  ctx: null,
  wakeLock: null,
  pendingEvents: [],
  buffer: null,
  gaps: new CaptureGapDetector(FRAME_MS),
  lostMs: 0,
  stallTicks: 0,
  lastAckSeen: -1,
};

// ---------- event log ----------
function logEvent(name, detail = {}) {
  const at = new Date().toISOString();
  const li = document.createElement("li");
  li.textContent = `${at.slice(11, 19)} ${name} ${Object.keys(detail).length ? JSON.stringify(detail) : ""}`;
  $("log").prepend(li);
  const message = { type: "event", name, at, detail };
  if (state.ws && state.ready && state.ws.readyState === WebSocket.OPEN) {
    state.ws.send(JSON.stringify(message));
  } else {
    state.pendingEvents.push(message);
  }
}

function warn(text) {
  $("warning").textContent = text;
  $("warning").hidden = !text;
}

// ---------- WebSocket with resend ----------
function connect() {
  if (state.finished) return;
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${scheme}://${location.host}/ws/record/${state.sessionId}`);
  ws.binaryType = "arraybuffer";
  state.ws = ws;
  state.ready = false;
  setConnection("connecting");

  ws.onopen = () => {
    ws.send(
      JSON.stringify({
        type: "hello",
        codec: "pcm16",
        rate: SAMPLE_RATE,
        resume_from_seq: state.buffer.highestAcked + 1,
        device: {
          ua: navigator.userAgent,
          standalone:
            Boolean(navigator.standalone) || matchMedia("(display-mode: standalone)").matches,
          context_rate: state.ctx ? state.ctx.sampleRate : null,
        },
      }),
    );
  };

  ws.onmessage = async (event) => {
    const msg = JSON.parse(event.data);
    if (msg.type === "hello_ack") {
      await state.buffer.ack(msg.next_seq - 1);
      // Resend until nothing new is buffered, so frames captured during the resend
      // are not skipped.
      let next = msg.next_seq;
      let resent = 0;
      for (;;) {
        const pending = await state.buffer.pendingFrom(next);
        if (pending.length === 0) break;
        for (const frame of pending) ws.send(frame);
        resent += pending.length;
        next = frameSeq(pending[pending.length - 1]) + 1;
      }
      state.ready = true;
      setConnection("online");
      if (state.reconnects > 0) logEvent("resent_after_reconnect", { frames: resent });
      for (const e of state.pendingEvents.splice(0)) ws.send(JSON.stringify(e));
      if (state.stopping) maybeSendStop();
    } else if (msg.type === "ack") {
      await state.buffer.ack(msg.seq);
      $("acked").textContent = String(msg.seq + 1);
      if (state.stopping) maybeSendStop();
    } else if (msg.type === "stopped") {
      state.finished = true;
      localStorage.removeItem(SESSION_KEY);
      await state.buffer.clear();
      setConnection("done");
      $("result").textContent =
        `Recording safe: ${(msg.duration_ms / 60000).toFixed(1)} min, ` +
        `lost ${(msg.lost_audio_ms / 1000).toFixed(1)} s ` +
        `(${msg.network_gaps.length} network gaps, ${msg.capture_gaps.length} capture gaps).`;
      ws.close();
    }
  };

  ws.onclose = () => {
    state.ready = false;
    if (state.finished) return;
    setConnection("offline");
    logEvent("ws_closed");
    state.reconnects++;
    setTimeout(connect, Math.min(500 * 2 ** Math.min(state.reconnects, 4), 5000));
  };
}

function setConnection(status) {
  $("connection").textContent = status;
  $("connection").dataset.status = status;
}

async function maybeSendStop() {
  const pending = await state.buffer.count();
  $("pending").textContent = String(pending);
  if (pending === 0 && state.ready) state.ws.send(JSON.stringify({ type: "stop" }));
}

// ---------- capture ----------
async function onFrame({ pcm, rms }) {
  const gap = state.gaps.onFrame(performance.now());
  if (gap) {
    state.lostMs += gap.duration_ms;
    logEvent("capture_gap", gap);
    warn(
      `Audio was not captured for ${(gap.duration_ms / 1000).toFixed(1)} s. Keep this screen open.`,
    );
    if (navigator.vibrate) navigator.vibrate(300);
  }
  const seq = state.seq++;
  const frame = encodeFrame(seq, pcm);
  await state.buffer.put(seq, frame);
  if (state.ready && state.ws.readyState === WebSocket.OPEN) state.ws.send(frame);
  $("level").value = Math.min(1, rms * 4);
  $("captured").textContent = String(state.seq);
}

async function createContext() {
  try {
    return new AudioContext({ sampleRate: SAMPLE_RATE }); // let the browser resample
  } catch (error) {
    logEvent("context_16k_rejected", { error: String(error) });
    return new AudioContext(); // worklet resamples instead
  }
}

async function start() {
  $("start").disabled = true;
  state.sessionId = crypto.randomUUID();
  localStorage.setItem(SESSION_KEY, state.sessionId);
  await state.buffer.clear();

  state.stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      channelCount: 1,
      echoCancellation: false,
      noiseSuppression: false,
      autoGainControl: true,
    },
  });
  const track = state.stream.getAudioTracks()[0];
  for (const name of ["mute", "unmute", "ended"]) {
    track.addEventListener(name, () => logEvent(`track_${name}`));
  }

  state.ctx = await createContext();
  state.ctx.onstatechange = () => logEvent("audio_context_state", { state: state.ctx.state });
  await state.ctx.audioWorklet.addModule("/static/worklet.js");
  const node = new AudioWorkletNode(state.ctx, "pcm-capture");
  node.port.onmessage = (event) => onFrame(event.data);
  state.ctx.createMediaStreamSource(state.stream).connect(node);
  logEvent("started", { context_rate: state.ctx.sampleRate, track: track.label });

  await requestWakeLock();
  state.startedAt = Date.now();
  setInterval(tick, 1000);
  connect();
  $("stop").disabled = false;
}

async function stop() {
  $("stop").disabled = true;
  state.stopping = true;
  logEvent("stop_pressed");
  state.stream.getTracks().forEach((t) => t.stop());
  await state.ctx.close();
  if (state.wakeLock) await state.wakeLock.release();
  setConnection(state.ready ? "uploading" : "offline");
  maybeSendStop();
}

function tick() {
  if (state.finished) return;
  const s = Math.floor((Date.now() - state.startedAt) / 1000);
  $("timer").textContent =
    `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  state.buffer.count().then((n) => ($("pending").textContent = String(n)));
  resendIfStalled();
  $("lost").textContent = (state.lostMs / 1000).toFixed(1);
}

// Safety net: if acks stop advancing while frames are buffered, resend them.
// The server ignores duplicates, so this never corrupts the recording.
async function resendIfStalled() {
  if (!state.ready || state.ws.readyState !== WebSocket.OPEN) return;
  const acked = state.buffer.highestAcked;
  state.stallTicks = acked === state.lastAckSeen ? state.stallTicks + 1 : 0;
  state.lastAckSeen = acked;
  if (state.stallTicks < 5 || (await state.buffer.count()) === 0) return;
  state.stallTicks = 0;
  const pending = await state.buffer.pendingFrom(acked + 1);
  for (const frame of pending) state.ws.send(frame);
  logEvent("resent_after_stall", { frames: pending.length });
}

// ---------- wake lock and lifecycle ----------
async function requestWakeLock() {
  if (!("wakeLock" in navigator)) {
    logEvent("wake_lock_unsupported");
    return;
  }
  try {
    state.wakeLock = await navigator.wakeLock.request("screen");
    state.wakeLock.addEventListener("release", () => logEvent("wake_lock_released"));
    logEvent("wake_lock_acquired");
  } catch (error) {
    logEvent("wake_lock_failed", { error: String(error) });
  }
}

document.addEventListener("visibilitychange", async () => {
  logEvent("visibility", { state: document.visibilityState });
  if (document.visibilityState === "visible" && state.ctx && !state.stopping) {
    if (state.ctx.state !== "running") await state.ctx.resume().catch(() => {});
    await requestWakeLock();
  }
});
for (const name of ["pagehide", "pageshow", "freeze", "resume", "online", "offline"]) {
  window.addEventListener(name, () => logEvent(name));
}

// ---------- boot ----------
(async () => {
  state.buffer = new FrameBuffer(await IdbStore.open());
  const leftover = localStorage.getItem(SESSION_KEY);
  const pending = await state.buffer.count();
  if (leftover && pending > 0) {
    // The page was closed mid-recording: upload what is still buffered on the phone.
    $("resume").hidden = false;
    $("resume").textContent = `Upload ${pending} buffered frames from the last recording`;
    $("resume").onclick = async () => {
      $("resume").disabled = true;
      state.sessionId = leftover;
      state.stopping = true;
      connect();
    };
  }
  $("start").onclick = () =>
    start().catch((e) => {
      logEvent("start_failed", { error: String(e) });
      warn(`Could not start: ${e.message}`);
      $("start").disabled = false;
    });
  $("stop").onclick = stop;
})();
