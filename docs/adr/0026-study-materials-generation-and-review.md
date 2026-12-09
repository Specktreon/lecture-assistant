# 0026. Study materials: generation with citations, fact check, review and publication

- Status: accepted
- Date: 2026-12-09

## Context

Blueprint P6: after a lecture, the AI drafts notes, a summary and flashcards from the
transcript. The teacher reviews, edits and publishes them; students read only what was
published. The blueprint names a hosted model and a TipTap editor. The owner wants
everything free and asked to avoid new dependencies.

## Decision

### Model

- `ai/llm.py` defines `LLMClient.complete_json(task, system, user, schema)`. A
  deterministic `FakeLLM` is the default (`LLM_PROVIDER=fake`, tests, CI and E2E).
- `OllamaLLM` (`LLM_PROVIDER=ollama`) calls a local Ollama with a JSON schema as
  `format`, temperature 0 and `LLM_CONTEXT_TOKENS` (16k) of context. The default model is
  `qwen2.5:7b`, already used for translation. No paid service. Token counts come from
  Ollama and are stored per run.

### Generation (`materials/generate.py`, prompt version `m2`)

- The transcript is sent as numbered lines `[S0042 12:05] text`. Every citation is a
  transcript line number (`seq`), not a segment id: corrected copies keep `seq`, so a
  citation stays valid after a correction.
- Outline: one call per window of 200 lines, so any lecture fits the context. The
  sections are then normalised to cover every line in order, at most 60 lines each.
- Per section: one call for notes blocks (key point, definition, explanation, example,
  formula, relationship) and one for at most 3 flashcards. Blocks or cards without a
  valid citation inside the section are dropped. Formulas are LaTeX text.
- The summary is written from the finished notes, citing their sources.
- Fact check: one verify call per section judges each block and card against the cited
  lines (supported, partial or unsupported). Items the check skips count as partial.
- An item is flagged while it is unresolved and either uncertain or not supported.
- A run row (`generation_runs`) records model, prompt version, tokens, duration and
  status. A failed run marks the job failed with retries; old materials stay.
- The final-transcript job enqueues `generate_materials` when a new version becomes
  current. That automatic run is skipped if a teacher already edited the materials.
  "Generate again" enqueues it with `{"force": true}`: it writes new versions, retires
  the old cards and keeps old versions.

### Storage and edits

- `materials` (lecture, kind, language) and immutable `material_versions` (JSON
  content, author ai or teacher). Flashcards are rows with a status (pending, approved,
  rejected, retired), so review is per card.
- A teacher edit creates a new version with an optimistic `base_version` (409 when it
  changed). Sources and verdicts stay server-owned: changing an item's text resolves
  it; "keep as is" resolves it without a change; blocks the teacher adds have no
  sources.

### Publication

- Publication is lecture-level (`lectures.materials_published_at/_by`). It is refused
  while anything is flagged (blocks, summary points, pending cards the check doubted)
  or when there are no notes.
- Publishing approves the unflagged pending cards, snapshots the approved cards into a
  deck version, and sets `materials.published_version` for notes, summary and deck.
  Students read exactly those versions, so later drafts never leak.
- Publish, unpublish, edits and card decisions are audited.

### Editor

- A block editor built from the existing form components (kind select and text area
  per block, section titles, add and remove) instead of TipTap. It needs no new
  dependency and keeps the data in the block structure the citations need.
- Citations render as time chips that link to `/lectures/{id}/transcript#line-{seq}`.

## Consequences

- A 7B local model can produce shallow notes. The fact check and the teacher review
  are the safeguard; a better local or hosted model can be plugged in behind
  `LLMClient` later.
- Out of scope here: translated materials, PDF downloads, slides and regenerating one
  section.
