# 0010. Recorder spike protocol and persistence

- Status: accepted
- Date: 2026-12-03

## Context

Blueprint risk 1: Safari on iOS may stop or suspend audio capture during a 2-hour lecture
(screen lock, app switch, calls), and networks drop. The spike must measure this without
losing audio silently, and its protocol is the starting point for the production `ingest`
process.

## Decision

- **Capture:** `AudioContext({sampleRate: 16000})` plus an AudioWorklet that emits PCM16
  mono. If the browser ignores the requested rate, the worklet downsamples with a box
  filter. Frames are 100 ms (3200 bytes).
- **Wire format:** binary WebSocket frames = 4-byte big-endian sequence number + PCM16 LE.
  JSON control messages: `hello` / `hello_ack{next_seq}`, `ack{seq}` every second (highest
  contiguous frame), `event`, `stop` / `stopped{summary}`.
- **Phone side:** every frame is stored in IndexedDB until acknowledged, then deleted.
  After a reconnect the phone resends from `next_seq`, plus a safety resend when acks
  stall. The session id is kept in `localStorage`, so after a crash or reload the page
  offers to upload what is still buffered. A Screen Wake Lock is held while recording.
- **Gap detection:** a capture-gap detector compares elapsed wall-clock time with captured
  audio; lifecycle events (visibility, track mute/ended, audio context state, socket
  closes) are logged with timestamps.
- **Server side:** frames are written at offset `seq × 3200` in `audio.pcm`, so order and
  duplicates do not matter; received sequence numbers are appended to `frames.idx`, so a
  server restart resumes the session. `stop` writes `audio.wav` and `gaps.json`.
- HTTPS for the phone comes from a Cloudflare quick tunnel during the test (no account, no
  new service in the stack).

## Consequences

- Verified locally with a synthetic audio source: an 8-second server outage and a page
  reload lost 0 ms. Real iPhone behaviour must still be measured with the checklist in
  `spikes/recorder/README.md`; the result decides web-only versus a native wrapper.
- Raw PCM16 at 16 kHz is about 230 MB per 2 hours (32 kB/s), acceptable on Wi-Fi and 4G. Compression (Opus)
  is a later optimisation if uplink bandwidth turns out to be a problem.
