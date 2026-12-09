# 0030. Uploaded recordings and lecture slides

- Status: accepted
- Date: 2026-12-09

## Context

Teachers often already have a recording of a lecture, made on a phone or a dictaphone,
and want the same transcript, translations, notes and flashcards as a live recording.
Many lectures also come with PDF slides. The slides contain the exact spelling of
names and technical terms that speech recognition gets wrong, and the structure of the
lecture. Students also want to download the slides.

## Decision

### Uploading a recording

- The browser decodes the file with `AudioContext.decodeAudioData`, which handles
  whatever the browser can play (MP3, M4A/AAC, WAV, OGG, WebM, most videos). It then
  mixes the audio down to 16 kHz mono PCM16 with an `OfflineAudioContext`. No ffmpeg
  and no new server dependency; the server receives the format it already stores.
- The audio is sent in numbered 30-second pieces (`PUT .../uploads/{session}/chunks/{n}`,
  raw `application/octet-stream`). These are the same pieces the live recorder
  archives, as `AudioChunk` rows and `{seq_from:07d}.wav` files. Everything after that
  (`assemble_wav`, final transcript, retention) works unchanged.
- An upload is a `RecordingSession` with the new status `uploading`. Starting an upload
  of a lecture with an unfinished one returns that session and the pieces it already
  has, so an interrupted upload resumes. Pieces can be sent again and replace the old
  ones. `complete` checks that pieces 0..n-1 are all there and that every piece but the
  last is a full 30 s. It then ends the session and queues `final_transcript` in the
  same transaction. `DELETE` cancels and removes the pieces.
- Uploads require the same consent confirmation and permission (`LECTURE_RECORD`) as
  live recording, and are audited (`recording.upload_started`, `recording.uploaded`,
  `recording.upload_cancelled`). An upload cannot start while a live recording is open.
- The live page and the final transcript ignore sessions still `uploading`.
- Limits: 4 hours (480 pieces) per upload; the browser refuses files over 1 GB before
  decoding them, since decoding holds the whole file in memory.

### Slides

- One PDF per lecture (`lecture_slides`), sent as a raw `application/pdf` body, up to
  50 MB, at most 300 pages. A new upload replaces the old one. The file is stored next
  to the audio (`{lecture}/slides/{id}.pdf`).
- Text is extracted once per page with **pypdf** (pure Python, BSD licence, no system
  libraries) and stored in `pages` (JSONB, at most 3,000 characters per page).
  Encrypted or unreadable files answer 422 `invalid-slides`. Scanned slides have no
  text; they can still be downloaded, and the page tells the teacher they will not
  help the AI.
- Staff manage slides (`SLIDES_MANAGE`). Students download them (`SLIDES_READ`) only
  once the lecture's materials are published; until then they get 404, like the
  materials themselves.

### Slides as AI context, never as a source

- **Speech recognition:** the final transcript gives Whisper an `initial_prompt` of at
  most 600 characters. It holds each page's first words (its title) and the most
  frequent longer words of the slides, so terms are spelled as the teacher writes
  them. `BatchASR.transcribe` gains an optional `prompt`.
- **Study materials** (`PROMPT_VERSION` m3): the outline prompt lists the slide titles
  so sections can reuse them. Each section's notes and flashcards prompt gets the two
  slide pages that share the most words with that section, capped at 1,500
  characters.
- The prompts say that slides only help with terms, spelling and structure. Every note,
  card and summary point must still cite transcript lines, and the existing validation
  drops anything that does not. The fact check compares items with transcript lines
  only. Students never see AI content that comes from the slides alone.

## Consequences

- An uploaded lecture is processed the same way as a live one. The live student view
  and live translation do not apply, because nobody watched it live.
- Uploading needs the page to stay open while the pieces are sent. A browser that
  cannot decode a format shows a message suggesting MP3, M4A or WAV.
- Slide selection is keyword overlap, not embeddings. It is simple and free, and good
  enough for choosing two pages per section. Embeddings can replace it later without
  changing the API.
- New dependency: `pypdf` (approved with the Milestone L plan).
