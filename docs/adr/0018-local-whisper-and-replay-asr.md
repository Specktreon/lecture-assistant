# 0018. Local Whisper and deterministic replay recognition

- Status: accepted
- Date: 2026-12-08

## Context

The blueprint proposes hosted streaming recognition, but the owner selected local
faster-whisper for Milestone E to keep operation free. Whisper processes audio windows
rather than a continuous streaming protocol. Tests must not require a model download,
GPU or provider credentials.

## Decision

- Both engines implement `StreamingASR` / `AsrStream` in `ai/asr.py`. Settings select
  `ASR_PROVIDER=replay` (default) or `whisper`; ingest has no engine-specific branches.
- `WhisperStreamingASR` uses faster-whisper with `WHISPER_MODEL=large-v3-turbo` by
  default. `WHISPER_DEVICE=auto` chooses CUDA when available and CPU otherwise. CUDA
  uses float16; CPU uses int8. Model loading and inference run outside the event loop,
  and one process shares a model with serialized inference.
- A local energy detector with an adaptive noise floor identifies speech. It retains
  300 ms of preroll, updates partials about once a second, and finalizes after 700 ms of
  silence or 15 seconds of continuous speech. Short clicks and low-confidence
  no-speech results are discarded. Pause and stop flush the current utterance.
- The optional `whisper` extra installs the recognition dependencies. It is not part
  of ordinary development or CI installation. Real recognition may download model
  weights on first use; no paid API is involved.
- `ReplayASR` consumes a JSON list of `{start_ms, end_ms, text}` and emits growing
  partials and finals as corresponding audio arrives. Without a script it emits
  numbered demo sentences. It does not recognize microphone speech.
- Playwright launches a dedicated replay ingest and Chromium with a generated synthetic
  microphone WAV. This exercises the real worklet, resampling, persistence, WebSocket,
  API and transcript database without a real microphone or model.

## Consequences

Tests are deterministic and recordings remain independent of inference failures. Live
Whisper latency and accuracy depend on the teacher's hardware; the bake-off and real
iPhone soak test still determine suitability for actual lectures. Replay text is demo
content and must not be presented as real recognition. A hosted fallback, batch ASR,
translation and student live delivery are outside Milestone E.
