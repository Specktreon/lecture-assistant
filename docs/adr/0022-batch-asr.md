# 0022. Batch speech recognition behind `BatchASR`

- Status: accepted
- Date: 2026-12-08

## Context

The final transcript re-transcribes the whole recording more carefully than the live
pass, with word timings for click-to-play and low-confidence highlighting. The project
must stay free and run without API keys (blueprint rule 7, ADR 0018).

## Decision

- `ai/batch.py` defines `BatchASR.transcribe(audio, language, duration_ms)` returning
  segments with confidence and words (text, start, end, probability).
- `WhisperBatchASR` runs local faster-whisper (`WHISPER_BATCH_MODEL`, default
  `large-v3-turbo`) with beam search 5, VAD and word timestamps, in a thread. It drops
  segments Whisper marks as probably silent. It shares the optional `whisper` extra.
- `ReplayBatchASR` returns the replay script's sentences that fall inside the audio,
  with even word timings, so tests and the demo need no model.
- `build_batch_asr` follows the same `ASR_PROVIDER` switch as live recognition.
- The job assembles one `recordings` row per recording session: the archived 30 s
  chunks joined into a 16 kHz PCM16 WAV (`{lecture}/{session}/master.wav`), streamed
  through a temporary file. A missing chunk becomes silence so later speech keeps its
  recorded time. Segment times stay relative to their recording session, like the
  live transcript.
- The web marks words with probability below 0.5 for review.

## Consequences

- A CPU-only machine processes a lecture slower than real time with the default model;
  operators can choose a smaller `WHISPER_BATCH_MODEL`. Recognition runs outside any
  database transaction.
- Speaker labels (diarization) remain out of scope.
