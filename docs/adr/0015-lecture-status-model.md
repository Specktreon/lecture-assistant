# 0015. Lecture status model

- Status: accepted
- Date: 2026-12-05

## Context

The blueprint's lecture states (upcoming, live, processing, published) depend on
recording and the material pipeline, which arrive in later phases. Milestone D needs
lectures that can be scheduled, edited, listed by week and removed.

## Decision

- `lectures.status` stores only what a person decides: `scheduled` or `archived`.
- **Upcoming and past are derived** from `scheduled_start` / `scheduled_end` (a lecture is
  past once its end, or its start when there is no end, is behind us). Nothing has to
  flip a stored flag at the right moment.
- `DELETE /lectures/{id}` **archives**; staff can list archived lectures
  (`include_archived=true`) and restore them with `PATCH {status: "scheduled"}`.
  Students never see archived lectures (404).
- Times are stored as `timestamptz`; the API accepts only timezone-aware datetimes and
  checks `end > start` (also a database check constraint). The web form uses the
  browser's time zone.
- `source_language` references `languages` (default `fr`), so the recorder knows the
  spoken language later.
- Live and processing states will be added with recording (Phase 3) as new stored values
  plus a migration of the check constraint, not by overloading these two.

## Consequences

- The course page groups lectures by calendar week (Monday start, local time) and shows
  status chips from the derived timing.
- Future states need a migration, which is the intended friction for a state machine
  that other processes will drive.
