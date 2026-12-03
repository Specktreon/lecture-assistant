# 0009. Voxtral model versions (blueprint conflict)

- Status: accepted
- Date: 2026-12-03

## Context

The blueprint names **Voxtral Mini Transcribe V2** as the default batch model
($0.003/min) and **Voxtral Realtime** as the default live model. Mistral's documentation
(checked 2026-12-03) shows:

- `voxtral-mini-transcribe-26-02` (V2) was **deprecated on 2026-10-31**. Its replacement
  is `voxtral-mini-transcribe-3-0`, $0.0035/min.
- `voxtral-mini-transcribe-realtime-3-0` exists at $0.008/min, but its WebSocket protocol
  is not documented publicly.
- An EU endpoint exists at `https://api.eu.mistral.ai` (+10 % price).

## Decision

- The bake-off's `voxtral-batch` provider uses `voxtral-mini-transcribe-3-0` through
  `POST /v1/audio/transcriptions` (multipart, FLAC upload, `context_bias` for glossary
  terms, segment timestamps). The model and base URL are overridable
  (`MISTRAL_BASE_URL`).
- **No Voxtral Realtime adapter yet.** It is added when Mistral documents the protocol;
  writing one against guessed messages would produce unreliable latency numbers.
- Cost figures in the blueprint (section 19) should read $0.0035/min for batch
  (about $0.21 per hour instead of $0.18).

## Consequences

- This is a deviation from the blueprint, reported to the project owner at the end of
  Milestone B.
- Live-mode candidates in the bake-off are, for now, limited to providers with a
  documented streaming API; the live default is undecided until one is measured.
