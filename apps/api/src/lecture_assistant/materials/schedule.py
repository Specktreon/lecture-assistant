"""Spaced repetition for flashcards: a small SM-2 variant (ADR 0027).

Each rating gives the card a new interval and ease. "Again" shows the card again in
ten minutes; "good" grows the interval by the ease; "easy" grows it faster.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

Rating = Literal["again", "hard", "good", "easy"]

START_EASE = 2.5
MIN_EASE = 1.3
MAX_INTERVAL_DAYS = 365.0
AGAIN_DAYS = 10 / (24 * 60)  # ten minutes


@dataclass(frozen=True)
class CardState:
    interval_days: float = 0.0
    ease: float = START_EASE
    reps: int = 0


@dataclass(frozen=True)
class Scheduled:
    due_at: datetime
    interval_days: float
    ease: float
    reps: int


def schedule(previous: CardState | None, rating: Rating, now: datetime) -> Scheduled:
    state = previous or CardState()
    ease, reps = state.ease, state.reps
    if rating == "again":
        interval, ease, reps = AGAIN_DAYS, max(MIN_EASE, ease - 0.2), 0
    elif rating == "hard":
        interval = 1.0 if reps == 0 else max(1.0, state.interval_days * 1.2)
        ease, reps = max(MIN_EASE, ease - 0.15), reps + 1
    elif rating == "good":
        interval = (1.0, 3.0)[reps] if reps < 2 else state.interval_days * ease
        reps += 1
    else:
        interval = 3.0 if reps == 0 else max(4.0, state.interval_days * ease * 1.3)
        ease, reps = ease + 0.15, reps + 1
    interval = min(interval, MAX_INTERVAL_DAYS)
    return Scheduled(now + timedelta(days=interval), interval, ease, reps)
