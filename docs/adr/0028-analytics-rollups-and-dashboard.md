# 0028. Analytics rollups, admin dashboard and "my activity"

- Status: accepted
- Date: 2026-12-09

## Context

Blueprint P7 (section 11): an admin dashboard with the section 11 metrics, read from
nightly rollups, and a page where students see (and download) their own activity.
Events, sessions and the domain tables already exist (Milestones C to I).

## Decision

### One long rollup table

- `daily_metrics (day, scope, key, metric, value)` instead of four fixed
  `daily_metrics_platform/_course/_lecture/_ai` tables. `scope` is platform, course,
  lecture, language or job; `key` is a course or lecture id, a language code or a job
  kind. Adding a metric needs no migration. The table holds no personal data.
- Ratios are stored as numerator and denominator (notes read and opened, failed and
  successful sign-ins, words changed and total, returned and live viewers), so any
  range adds up correctly. Distinct users cannot be added across days: the KPI row
  shows the trailing 7- and 30-day active users stored on the last day; weekly and
  per-course figures are sums or averages of daily distinct counts and say so.
- Medians: per-lecture values (time to publish) are kept per lecture, so the dashboard
  takes a true median; job durations are daily medians, weighted by job count.

### Computing a day

- `analytics/rollup.py` rebuilds one local day in one transaction (delete, compute,
  insert), so reruns are safe. Days are local to `ANALYTICS_TIMEZONE` (Europe/Paris);
  Postgres converts the midnights with its own time-zone database, so the app needs no
  `tzdata` package on Windows.
- Sources: `user_sessions` (active users, session length), auth events, client usage
  events, `flashcard_reviews` (ratings, decks completed), `recording_sessions`,
  `lectures` publication columns, transcripts (words corrected, by a word-level diff of
  the corrected copy against the final), `processing_jobs` and `generation_runs`.
- Definitions: notes count as read after 30 visible seconds; a deck is completed the
  day a student has rated every approved card once; the return rate counts live
  viewers of a lecture a week ago who had a session since; attendance is the day's
  live viewers over active enrollments.
- The worker reruns today and yesterday every hour (minute 7), so the dashboard is at
  most an hour old and the 00:07 run closes the previous day.
  `python -m lecture_assistant.analytics --days N` backfills.

### Client events

The web app now emits `course.opened`, `lecture.opened`, `notes.opened`, `notes.read`
(visible seconds and scroll depth, sent once when the notes are left),
`summary.viewed`, `flashcards.opened`, `transcript.viewed` and
`transcript.language_changed`. Only students are counted on the materials and
transcript pages: staff reviewing drafts are not readers.

### Endpoints and pages

- `GET /admin/analytics/dashboard?days=7..365` (admin) reads only rollups.
- `GET /me/activity` computes the caller's own figures on request from their rows;
  `GET /me/activity/export` downloads everything analytics holds about them as JSON.
- `/admin/analytics`: KPI row, four weekly bar charts, fact panels, top courses and
  lectures, languages and AI jobs. `/activity`: own figures, two 30-day charts, per
  course, and the download.
- Charts are drawn in SVG without a chart library: single series in a new `--chart`
  token (checked with the dataviz palette validator in both themes and by the
  contrast test), hover and keyboard tooltips, and a table view for each chart.

## Not measured yet

- Live latency p50/p95: the ingest does not record it yet (needs instrumentation).
- Transcript and notes downloads: downloads (S3) are not built.
- AI cost per lecture hour: all models are local and free; the dashboard shows token
  counts instead.
- Teacher course analytics (aggregates with a minimum group of 5) and raw-event
  retention (13 months) belong with the P8 privacy and retention work.
