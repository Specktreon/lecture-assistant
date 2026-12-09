# 0027. Flashcard spaced repetition

- Status: accepted
- Date: 2026-12-09

## Context

Students study the published flashcards of a lecture all year. They need cards to come
back at growing intervals without an external service or dependency.

## Decision

- A small SM-2 variant in `materials/schedule.py`, a pure function
  `schedule(previous, rating, now)`. Ratings: again, hard, good, easy.
- Again: due in 10 minutes, repetitions reset, ease −0.2. Hard: interval × 1.2 (at
  least 1 day), ease −0.15. Good: 1 day, then 3 days, then interval × ease. Easy: as
  good × 1.3, ease +0.15. Ease starts at 2.5, stays within 1.3 and 3.0; intervals stop
  at 365 days.
- Every rating is a `flashcard_reviews` row (user, card, rating, due date, interval,
  ease, repetitions). A user's state for a card is their latest review, found by the
  highest review id. History is kept for later analytics.
- `GET /lectures/{id}/flashcards/study` returns the published deck with the caller's
  due dates, due cards first. The study page shows due cards one at a time (question,
  then answer, then the four ratings) and offers to practise all cards when none are
  due.

## Consequences

- No per-user tuning (FSRS) yet; the review history allows it later.
- Reviews are per student and never visible to teachers individually.
