"""A user's own study activity (blueprint N3), computed on request from their own rows.

Only the caller's events and flashcard reviews are read, so this needs no rollup and
shows nothing about anyone else.
"""

import uuid
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics.rollup import NOTES_READ_SECONDS, local_today
from lecture_assistant.analytics.schemas import ActivityCourse, ActivityDay, MyActivity

DAYS = 30
EXPORT_MONTHS = 13

# Per local day: visible live seconds, notes read, flashcard ratings.
PER_DAY = """
select day, sum(live) as live, sum(notes) as notes, sum(reviews) as reviews from (
  select cast(occurred_at at time zone :tz as date) as day,
         case when event_name = 'live.heartbeat'
              then (properties->>'visible_s')::int else 0 end as live,
         case when event_name = 'notes.read' and (properties->>'seconds')::int >= :read
              then 1 else 0 end as notes,
         0 as reviews
  from analytics_events
  where user_id = :user and event_name in ('live.heartbeat', 'notes.read')
    and occurred_at >= :since
  union all
  select cast(reviewed_at at time zone :tz as date), 0, 0, 1
  from flashcard_reviews where user_id = :user and reviewed_at >= :since
) x group by 1 order by 1
"""

PER_COURSE = """
select c.id, c.title,
       count(distinct x.lecture_id) filter (where x.live > 0) as lectures,
       sum(x.live) as live, sum(x.notes) as notes, sum(x.reviews) as reviews
from (
  select l.course_id, ev.lecture_id,
         case when ev.event_name = 'live.heartbeat'
              then (ev.properties->>'visible_s')::int else 0 end as live,
         case when ev.event_name = 'notes.read' and (ev.properties->>'seconds')::int >= :read
              then 1 else 0 end as notes,
         0 as reviews
  from analytics_events ev join lectures l on l.id = ev.lecture_id
  where ev.user_id = :user and ev.event_name in ('live.heartbeat', 'notes.read')
  union all
  select l.course_id, l.id, 0, 0, 1
  from flashcard_reviews r
  join flashcards f on f.id = r.flashcard_id
  join materials m on m.id = f.deck_id
  join lectures l on l.id = m.lecture_id
  where r.user_id = :user
) x join courses c on c.id = x.course_id
group by 1, 2 order by sum(x.live) + sum(x.reviews) desc, 2
"""

# Cards whose latest rating says they are due again.
DUE = """
select count(*) from flashcard_reviews r
join (select flashcard_id, max(id) as id from flashcard_reviews where user_id = :user
      group by 1) latest on latest.id = r.id
join flashcards f on f.id = r.flashcard_id and f.status = 'approved'
where r.due_at <= :now
"""

EXPORT_EVENTS = """
select event_name, category, occurred_at, course_id, lecture_id, properties
from analytics_events where user_id = :user and occurred_at >= :since
order by occurred_at
"""

EXPORT_REVIEWS = """
select flashcard_id, rating, reviewed_at, due_at, interval_days from flashcard_reviews
where user_id = :user order by reviewed_at
"""


def streak(active: set[date], today: date) -> int:
    """Consecutive active days ending today (or yesterday, if today is still empty)."""
    day = today if today in active else today - timedelta(days=1)
    count = 0
    while day in active:
        count += 1
        day -= timedelta(days=1)
    return count


async def my_activity(db: AsyncSession, user_id: uuid.UUID, tz: str, now: datetime) -> MyActivity:
    today = await local_today(db, tz, now)
    first = today - timedelta(days=DAYS - 1)
    params: dict[str, Any] = {
        "user": user_id,
        "tz": tz,
        "read": NOTES_READ_SECONDS,
        "since": now - timedelta(days=366),
        "now": now,
    }
    per_day = {row.day: row for row in await db.execute(text(PER_DAY), params)}
    days = []
    for offset in range(DAYS):
        day = first + timedelta(days=offset)
        row = per_day.get(day)
        days.append(
            ActivityDay(
                day=day,
                live_minutes=round((row.live if row else 0) / 60, 1),
                notes_read=int(row.notes) if row else 0,
                flashcard_reviews=int(row.reviews) if row else 0,
            )
        )
    courses = [
        ActivityCourse(
            course_id=row.id,
            title=row.title,
            lectures_attended=int(row.lectures),
            live_minutes=round(int(row.live) / 60, 1),
            notes_read=int(row.notes),
            flashcard_reviews=int(row.reviews),
        )
        for row in await db.execute(text(PER_COURSE), params)
    ]
    return MyActivity(
        live_minutes=round(sum(course.live_minutes for course in courses), 1),
        lectures_attended=sum(course.lectures_attended for course in courses),
        notes_read=sum(course.notes_read for course in courses),
        flashcard_reviews=sum(course.flashcard_reviews for course in courses),
        cards_due=int(await db.scalar(text(DUE), params) or 0),
        streak_days=streak(
            {day for day, row in per_day.items() if row.live or row.notes or row.reviews}, today
        ),
        days=days,
        courses=courses,
    )


async def export(db: AsyncSession, user_id: uuid.UUID, now: datetime) -> dict[str, Any]:
    """Everything analytics holds about the caller, as plain JSON (GDPR access)."""
    params = {"user": user_id, "since": now - timedelta(days=EXPORT_MONTHS * 31)}
    events = [
        {**row._asdict(), "occurred_at": row.occurred_at.isoformat()}
        for row in await db.execute(text(EXPORT_EVENTS), params)
    ]
    reviews = [
        {
            **row._asdict(),
            "reviewed_at": row.reviewed_at.isoformat(),
            "due_at": row.due_at.isoformat(),
        }
        for row in await db.execute(text(EXPORT_REVIEWS), params)
    ]
    for item in (*events, *reviews):
        for key, value in item.items():
            if isinstance(value, uuid.UUID):
                item[key] = str(value)
    return {"exported_at": now.isoformat(), "events": events, "flashcard_reviews": reviews}
