# 0021. Transcript versions, teacher corrections and publication

- Status: accepted
- Date: 2026-12-08

## Context

Blueprint P4 keeps the live transcript, adds a more accurate final transcript and lets
the teacher correct and publish it. Students must never see an unreviewed transcript
unless the teacher chooses to publish it, and no version may silently overwrite
another.

## Decision

- A lecture has numbered versions per kind: `live` (one), `final` (one per batch run)
  and `corrected`. Exactly one is `is_current` (partial unique index). Version
  switches lock the lecture row, unset the old current row and flush before setting the
  new one.
- `live` and `final` segments are never changed.
- A new `final` becomes current only when the current version is `live` or `final`.
  It never replaces a `corrected` version: teacher corrections win over reprocessing.
  An empty result never replaces the live text.
- **Corrections.** The first correction copies the current version into a new
  `corrected` version (`based_on_id` points at the source) and makes it current. Later
  corrections edit that copy in place; it is the teacher's working copy. Each change
  writes an `audit_log` row with the before and after text in the same transaction, and
  a `transcript.segment_corrected` analytics event without any text. Word timings of a
  corrected line are dropped.
- Edits carry the `transcript_id` the teacher was looking at; a different current
  version answers `409 transcript-changed`, so an edit never lands on a version the
  teacher has not seen.
- **Publication** is a lecture property (`transcript_published_at`, `_by`), audited.
  Publishing needs at least one line. It publishes whatever version is current, so
  later corrections are visible to students as soon as they are saved.
- Students and other non-staff members get `404 transcript-not-published` until then
  (policy allows the read; the router hides the resource, as for archived lectures).
  They never receive word timings, processing status or audio links.

## Consequences

- One table pair serves every version; history stays queryable for later milestones
  (materials generated from a given version).
- Editing in place means intermediate corrected states are recoverable from the audit
  log, not from separate versions. That keeps storage linear in the lecture length.
