# 0025. Translation units, live translation and re-translation

- Status: accepted
- Date: 2026-12-08

## Context

Blueprint P5: students read the lecture in their language, live and afterwards.
Finals are translated once per sentence and language and fanned out to every student
on that language. Corrections must re-translate only what changed.

## Decision

### Sentences and storage

- `transcripts/sentences.py` assembles final lines into sentences. A sentence closes on
  sentence-ending punctuation (Latin, Arabic and CJK), when it spans `SENTENCE_MAX_MS`
  (8 s), at a recording-session change, or at the end when the transcript is complete.
  Existing unit ends are passed as forced boundaries, so sentence boundaries never move
  once a unit exists.
- `translation_units` (transcript, language, `seq_from..seq_to`, text, model and
  prompt version) stores one sentence in one language, unique on
  `(transcript_id, seq_from, language)`. Inserts use `on conflict do nothing`, so
  concurrent producers cannot duplicate a unit.

### Live translation runs in the ingest process

- The blueprint queues live translation to the worker. We run it in the ingest
  process instead, as one background task per open recording, woken after each final
  is committed. This avoids a queue round trip on the latency path (target p50 ≤ 3.5 s)
  and keeps the worker for batch work. The task never blocks recording: it has its own
  database sessions and errors only log.
- Which languages to translate: the SSE endpoint records each viewer's `?lang=` in a
  Redis sorted set `live:{lecture}:languages` (score = expiry), refreshed on connect and
  every heartbeat with `LIVE_LANGUAGE_TTL_SECONDS` (45 s). The ingest reads the
  unexpired members. No reader, no translation calls. The spoken language is skipped.
- Only the last 30 sentences of the last 80 lines are translated live, so a late
  joiner does not trigger a translation of the whole lecture.
- Each sentence is tried four times (after 0, 0.5, 1.5 and 3 s). Then the ingest
  publishes `translation.failed` once and does not retry that sentence live; the batch
  job later fills it in.
- Success publishes `translation {seq_from, seq_to, lang, text, session_id}`. When the
  recording stops, a last pass closes the tail sentence (bounded to 30 s); the recorder
  does not wait for it.

### Delivery

- `GET /lectures/{id}/live?lang=xx` sends translation events of that language only
  (the cursor still advances past the others), and its snapshot includes the stored
  units overlapping the snapshot lines. `GET .../live/state?lang=` and
  `GET .../transcript?lang=` return `translations` the same way. An unknown or
  disabled language is a 422 `unknown-language`.
- The browser groups lines under the unit covering them: translation large (with
  `lang` and `dir`), original smaller underneath, with a "hide original" toggle. The
  choice is kept in `localStorage`.

### Batch and corrections

- A `translate_transcript` job translates the current transcript into every language
  enabled for live except the source. It is idempotent: it drops units whose range no
  longer matches a sentence and only translates missing ones. It is enqueued in the
  same transaction as a new current final version and on every correction, and it
  defers while a recording is open.
- A correction deletes the units overlapping the corrected line before enqueueing the
  job; making the `corrected` copy copies the units with it. So only the changed
  sentence is translated again.

## Consequences

- Live translation cost scales with languages in use, not with students.
- Live translation in the ingest couples it to the translator's availability; a slow
  or missing Ollama only delays or fails translations, never the transcript.
- A sentence that failed live stays untranslated until the batch job runs after the
  final transcript.
