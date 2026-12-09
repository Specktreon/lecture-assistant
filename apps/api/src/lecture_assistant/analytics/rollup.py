"""Daily analytics rollups (blueprint section 11, ADR 0028).

`rollup_day` rebuilds every `daily_metrics` row of one local day from the domain tables
and the event stream: delete, recompute, insert, in one transaction, so running it
again (hourly for today and yesterday, or as a backfill) is always safe. Ratios are
stored as numerator and denominator so the dashboard can add them up over any range.
No personal data is stored: keys are course and lecture ids, language codes or job
kinds.
"""

import difflib
import logging
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lecture_assistant.analytics.models import DailyMetric

logger = logging.getLogger(__name__)

# A student counts as having read the notes after this many visible seconds.
NOTES_READ_SECONDS = 30
RETURN_WINDOW_DAYS = 7


# Local midnights as UTC instants. Postgres converts with its own time-zone database,
# so the app needs none (Windows has no system one).
MIDNIGHTS = """
select (d::timestamp) at time zone :tz as start,
       ((d + 1)::timestamp) at time zone :tz as "end",
       ((d - 6)::timestamp) at time zone :tz as week_start,
       ((d - 29)::timestamp) at time zone :tz as month_start,
       ((d - cast(:back as integer))::timestamp) at time zone :tz as back_start,
       ((d - cast(:back as integer) + 1)::timestamp) at time zone :tz as back_end
from (select cast(:day as date) as d) x
"""


@dataclass(frozen=True)
class Window:
    """One local day as UTC instants, plus the trailing week and month and the day a
    week earlier (for the return rate)."""

    day: date
    start: datetime
    end: datetime
    week_start: datetime
    month_start: datetime
    back_start: datetime
    back_end: datetime

    @classmethod
    async def load(cls, db: AsyncSession, day: date, tz: str) -> "Window":
        row = (
            await db.execute(text(MIDNIGHTS), {"day": day, "tz": tz, "back": RETURN_WINDOW_DAYS})
        ).one()
        return cls(day=day, **row._asdict())

    @property
    def params(self) -> dict[str, Any]:
        return {
            "start": self.start,
            "end": self.end,
            "week_start": self.week_start,
            "month_start": self.month_start,
            "back_start": self.back_start,
            "back_end": self.back_end,
            "read_seconds": NOTES_READ_SECONDS,
        }


Row = tuple[str, str, str, float]  # scope, key, metric, value

# --- platform -----------------------------------------------------------------------

ACTIVE = """
select count(distinct user_id) from user_sessions
where started_at < :end and coalesce(ended_at, last_seen_at) >= {since}
"""

PLATFORM = {
    "users_total": "select count(*) from users where created_at < :end",
    "registrations": "select count(*) from users where created_at >= :start and created_at < :end",
    "dau": ACTIVE.format(since=":start"),
    "wau": ACTIVE.format(since=":week_start"),
    "mau": ACTIVE.format(since=":month_start"),
    "active_students": """
        select count(distinct s.user_id) from user_sessions s
        join user_roles r on r.user_id = s.user_id and r.role = 'student'
        where s.started_at < :end and coalesce(s.ended_at, s.last_seen_at) >= :start
    """,
    "sessions": """
        select count(*) from user_sessions where started_at >= :start and started_at < :end
    """,
    "sessions_ended": """
        select count(*) from user_sessions where ended_at >= :start and ended_at < :end
    """,
    "session_seconds": """
        select coalesce(sum(extract(epoch from ended_at - started_at)), 0) from user_sessions
        where ended_at >= :start and ended_at < :end
    """,
    "logins": """
        select count(*) from analytics_events where event_name = 'auth.login_succeeded'
        and occurred_at >= :start and occurred_at < :end
    """,
    "failed_logins": """
        select count(*) from analytics_events where event_name = 'auth.login_failed'
        and occurred_at >= :start and occurred_at < :end
    """,
    "lectures_recorded": """
        select count(distinct lecture_id) from recording_sessions
        where started_at >= :start and started_at < :end
    """,
    "recording_seconds": """
        select coalesce(sum(duration_ms), 0) / 1000.0 from recording_sessions
        where ended_at >= :start and ended_at < :end
    """,
    "transcripts_published": """
        select count(*) from lectures
        where transcript_published_at >= :start and transcript_published_at < :end
    """,
    "materials_published": """
        select count(*) from lectures
        where materials_published_at >= :start and materials_published_at < :end
    """,
}

# --- per course, lecture and language (from events) ------------------------------------

# Every event of the day with its lecture's course filled in.
DAY_EVENTS = """
with e as (
  select ev.user_id, ev.event_name, ev.occurred_at, ev.properties, ev.lecture_id,
         coalesce(ev.course_id, l.course_id) as course_id
  from analytics_events ev left join lectures l on l.id = ev.lecture_id
  where ev.occurred_at >= :start and ev.occurred_at < :end and ev.category <> 'auth'
)
"""

EVENT_COUNTS = """
  count(*) filter (where event_name = 'live.heartbeat') as heartbeats,
  coalesce(sum((properties->>'visible_s')::int)
           filter (where event_name = 'live.heartbeat'), 0) as live_seconds,
  count(distinct user_id) filter (where event_name = 'live.heartbeat') as live_viewers,
  count(*) filter (where event_name = 'lecture.opened') as lecture_opens,
  count(*) filter (where event_name = 'course.opened') as course_opens,
  count(*) filter (where event_name = 'notes.opened') as notes_opened,
  count(*) filter (where event_name = 'notes.read'
                   and (properties->>'seconds')::int >= :read_seconds) as notes_read,
  count(*) filter (where event_name = 'summary.viewed') as summaries_viewed,
  count(*) filter (where event_name = 'transcript.viewed') as transcript_views,
  count(*) filter (where event_name = 'flashcards.opened') as flashcards_opened,
  count(*) filter (where event_name = 'transcript.language_changed') as language_switches,
  count(distinct user_id) as active_users
"""

# The queries below are composed from the constants above only, never from input.
BY_COURSE = (
    DAY_EVENTS + f"select course_id, {EVENT_COUNTS} from e where course_id is not null group by 1"  # noqa: S608
)
BY_LECTURE = (
    DAY_EVENTS + f"select lecture_id, {EVENT_COUNTS} from e where lecture_id is not null group by 1"  # noqa: S608
)

# Viewers per minute while live: peak and average over the minutes someone watched.
LIVE_MINUTES = (
    DAY_EVENTS  # noqa: S608
    + """
, m as (
  select lecture_id, date_trunc('minute', occurred_at) as minute, count(distinct user_id) as n
  from e where event_name = 'live.heartbeat' and lecture_id is not null group by 1, 2
)
select lecture_id, max(n) as peak, avg(n) as average from m group by 1
"""
)

BY_LANGUAGE = (
    DAY_EVENTS  # noqa: S608
    + """
select lang, sum(viewers) as live_viewers, sum(switches) as switches_to from (
  select properties->>'language' as lang, count(distinct user_id) as viewers, 0 as switches
  from e where event_name = 'live.heartbeat' and properties ? 'language' group by 1
  union all
  select properties->>'to', 0, count(*)
  from e where event_name = 'transcript.language_changed' group by 1
) x where lang is not null group by 1
"""
)

# --- learning (from flashcard_reviews) -----------------------------------------------

REVIEWS = """
select l.course_id, m.lecture_id, count(*) as reviews, count(distinct r.user_id) as students
from flashcard_reviews r
join flashcards f on f.id = r.flashcard_id
join materials m on m.id = f.deck_id
join lectures l on l.id = m.lecture_id
where r.reviewed_at >= :start and r.reviewed_at < :end
group by 1, 2
"""

REVIEWERS = """
select count(distinct user_id) from flashcard_reviews
where reviewed_at >= :start and reviewed_at < :end
"""

# A deck is completed the day a student has rated every approved card at least once.
DECKS_COMPLETED = """
with deck as (
  select m.lecture_id, count(*) as size from flashcards f join materials m on m.id = f.deck_id
  where f.status = 'approved' group by 1
), progress as (
  select r.user_id, m.lecture_id,
         count(distinct r.flashcard_id) as done_by_end,
         count(distinct r.flashcard_id) filter (where r.reviewed_at < :start) as done_before
  from flashcard_reviews r
  join flashcards f on f.id = r.flashcard_id and f.status = 'approved'
  join materials m on m.id = f.deck_id
  where r.reviewed_at < :end
  group by 1, 2
  having bool_or(r.reviewed_at >= :start)
)
select p.lecture_id, l.course_id, count(*) from progress p
join deck d using (lecture_id) join lectures l on l.id = p.lecture_id
where p.done_by_end >= d.size and p.done_before < d.size
group by 1, 2
"""

# Students who watched a lecture live a week ago, and how many came back since.
RETURNS = """
with viewers as (
  select distinct ev.lecture_id, ev.user_id from analytics_events ev
  where ev.event_name = 'live.heartbeat' and ev.lecture_id is not null
    and ev.occurred_at >= :back_start and ev.occurred_at < :back_end
)
select v.lecture_id, count(*) as viewers,
       count(*) filter (where exists (
         select 1 from user_sessions s where s.user_id = v.user_id
         and s.started_at < :end and coalesce(s.ended_at, s.last_seen_at) >= :back_end
       )) as returned
from viewers v group by 1
"""

ENROLLED = """
select l.id, count(e.user_id) from lectures l
left join course_enrollments e on e.course_id = l.course_id and e.status = 'active'
where l.id = any(:ids) group by 1
"""

# --- teachers ----------------------------------------------------------------------

PUBLISHED = """
select l.id, l.course_id,
       extract(epoch from l.transcript_published_at - max(s.ended_at)) / 60 as lag_minutes
from lectures l left join recording_sessions s on s.lecture_id = l.id and s.ended_at is not null
where l.transcript_published_at >= :start and l.transcript_published_at < :end
group by 1, 2
"""

CURRENT_TRANSCRIPT = """
select t.id, t.kind, t.based_on_id from transcripts t
where t.lecture_id = :lecture and t.is_current
"""

SEGMENT_TEXT = "select text from transcript_segments where transcript_id = :id order by seq"

GAPS = """
select lecture_id, coalesce(sum(jsonb_array_length(gaps)), 0) from recording_sessions
where ended_at >= :start and ended_at < :end group by 1
"""

# --- AI jobs ------------------------------------------------------------------------

JOBS = """
select kind,
       count(*) filter (where status = 'succeeded') as succeeded,
       count(*) filter (where status = 'failed') as failed,
       percentile_cont(0.5) within group (order by extract(epoch from finished_at - started_at))
         filter (where status = 'succeeded' and started_at is not null) as duration_p50_s
from processing_jobs
where finished_at >= :start and finished_at < :end and status in ('succeeded', 'failed')
group by 1
"""

TOKENS = """
select coalesce(sum(input_tokens), 0), coalesce(sum(output_tokens), 0)
from generation_runs where finished_at >= :start and finished_at < :end
"""


def _rows(scope: str, key: Any, values: dict[str, Any]) -> Iterable[Row]:
    for metric, value in values.items():
        if value is not None:
            yield scope, str(key) if key is not None else "", metric, float(value)


def words_changed(before: list[str], after: list[str]) -> int:
    """Words of `before` that a correction replaced or removed (word-level diff)."""
    matcher = difflib.SequenceMatcher(a=before, b=after, autojunk=False)
    kept = sum(block.size for block in matcher.get_matching_blocks())
    return len(before) - kept


async def _words(db: AsyncSession, transcript_id: uuid.UUID) -> list[str]:
    lines = (await db.scalars(text(SEGMENT_TEXT), {"id": transcript_id})).all()
    return " ".join(lines).split()


async def _corrections(db: AsyncSession, lecture_id: uuid.UUID) -> tuple[int, int] | None:
    """(words in the final transcript, words the teacher changed) for the published one."""
    current = (await db.execute(text(CURRENT_TRANSCRIPT), {"lecture": lecture_id})).first()
    if current is None:
        return None
    if current.kind != "corrected" or current.based_on_id is None:
        total = len(await _words(db, current.id))
        return total, 0
    before = await _words(db, current.based_on_id)
    after = await _words(db, current.id)
    return len(before), words_changed(before, after)


Metrics = dict[str, dict[str, Any]]


def _add(target: dict[str, Any], metric: str, value: float) -> None:
    target[metric] = target.get(metric, 0) + value


class _Day:
    """Collects one day's metrics per scope while the queries run."""

    def __init__(self, db: AsyncSession, window: Window) -> None:
        self.db = db
        self.params = window.params
        self.platform: dict[str, Any] = {}
        self.courses: Metrics = {}
        self.lectures: Metrics = {}
        self.languages: Metrics = {}
        self.jobs: Metrics = {}

    async def all(self, sql: str, **extra: Any) -> list[Any]:
        return list((await self.db.execute(text(sql), {**self.params, **extra})).all())

    async def scalar(self, sql: str) -> Any:
        return (await self.db.execute(text(sql), self.params)).scalar()

    def lecture(self, lecture_id: object) -> dict[str, Any]:
        return self.lectures.setdefault(str(lecture_id), {})

    def course(self, course_id: object) -> dict[str, Any]:
        return self.courses.setdefault(str(course_id), {})

    async def usage(self) -> None:
        for sql, target in ((BY_COURSE, self.course), (BY_LECTURE, self.lecture)):
            for row in await self.all(sql):
                values = row._asdict()
                target(values.pop(row._fields[0])).update(values)
        for lecture_id, peak, average in await self.all(LIVE_MINUTES):
            self.lecture(lecture_id).update(live_peak=peak, live_average=round(float(average), 2))
        watched = [uuid.UUID(k) for k, v in self.lectures.items() if v.get("live_viewers")]
        if watched:
            for lecture_id, enrolled in await self.all(ENROLLED, ids=watched):
                self.lecture(lecture_id)["enrolled"] = enrolled
        for lang, viewers, switches in await self.all(BY_LANGUAGE):
            self.languages[lang] = {"live_viewers": viewers, "switches_to": switches}

    async def learning(self) -> None:
        for course_id, lecture_id, reviews, students in await self.all(REVIEWS):
            self.lecture(lecture_id).update(flashcard_reviews=reviews, reviewing_students=students)
            _add(self.course(course_id), "flashcard_reviews", reviews)
            _add(self.platform, "flashcard_reviews", reviews)
        self.platform["reviewing_students"] = await self.scalar(REVIEWERS)
        for lecture_id, course_id, count in await self.all(DECKS_COMPLETED):
            self.lecture(lecture_id)["decks_completed"] = count
            _add(self.course(course_id), "decks_completed", count)
            _add(self.platform, "decks_completed", count)
        for lecture_id, viewers, returned in await self.all(RETURNS):
            self.lecture(lecture_id).update(return_viewers=viewers, returned_7d=returned)
            _add(self.platform, "return_viewers", viewers)
            _add(self.platform, "returned_7d", returned)

    async def teaching(self) -> None:
        for lecture_id, _course_id, lag in await self.all(PUBLISHED):
            lecture = self.lecture(lecture_id)
            if lag is not None:
                lecture["publish_lag_minutes"] = round(float(lag), 1)
            counted = await _corrections(self.db, lecture_id)
            if counted is not None:
                lecture["words_total"], lecture["words_changed"] = counted
                _add(self.platform, "words_total", counted[0])
                _add(self.platform, "words_changed", counted[1])
        for lecture_id, gaps in await self.all(GAPS):
            self.lecture(lecture_id)["recording_gaps"] = gaps
            _add(self.platform, "recording_gaps", gaps)

    async def ai(self) -> None:
        for row in await self.all(JOBS):
            values = row._asdict()
            self.jobs[values.pop("kind")] = values
        tokens_in, tokens_out = (await self.all(TOKENS))[0]
        if tokens_in or tokens_out:
            self.jobs.setdefault("generate_materials", {}).update(
                input_tokens=tokens_in, output_tokens=tokens_out
            )

    def rows(self) -> list[Row]:
        rows = list(_rows("platform", None, self.platform))
        for scope, metrics in (
            ("course", self.courses),
            ("lecture", self.lectures),
            ("language", self.languages),
            ("job", self.jobs),
        ):
            for key, values in metrics.items():
                # Zero rows carry no information: a missing row reads as zero.
                rows.extend(row for row in _rows(scope, key, values) if row[3] != 0)
        return rows


async def compute(db: AsyncSession, window: Window) -> list[Row]:
    day = _Day(db, window)
    for metric, sql in PLATFORM.items():
        day.platform[metric] = await day.scalar(sql)
    await day.usage()
    await day.learning()
    await day.teaching()
    await day.ai()
    return day.rows()


async def rollup_day(db: AsyncSession, day: date, tz: str) -> int:
    """Rebuild one day's metrics in the caller's transaction. Returns the row count."""
    rows = await compute(db, await Window.load(db, day, tz))
    await db.execute(delete(DailyMetric).where(DailyMetric.day == day))
    if rows:
        await db.execute(
            insert(DailyMetric),
            [
                {"day": day, "scope": scope, "key": key, "metric": metric, "value": value}
                for scope, key, metric, value in rows
            ],
        )
    return len(rows)


async def local_today(db: AsyncSession, tz: str, now: datetime | None = None) -> date:
    today = await db.scalar(
        text("select cast(cast(:now as timestamptz) at time zone :tz as date)"),
        {"now": now or datetime.now().astimezone(), "tz": tz},
    )
    if not isinstance(today, date):  # pragma: no cover - Postgres always returns a date
        raise TypeError("local date")
    return today


async def rollup_recent(
    sessionmaker: async_sessionmaker[AsyncSession],
    tz: str,
    *,
    days: int = 2,
    now: datetime | None = None,
) -> int:
    """Rebuild today and the days before it (the worker runs this every hour)."""
    async with sessionmaker() as db:
        today = await local_today(db, tz, now)
    total = 0
    for offset in range(days):
        async with sessionmaker() as db, db.begin():
            total += await rollup_day(db, today - timedelta(days=offset), tz)
    logger.info("analytics.rolled_up", extra={"days": days, "rows": total})
    return total
