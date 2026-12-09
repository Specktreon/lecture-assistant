"""Course analytics for its teachers, read only from `daily_metrics` (ADR 0029).

Teachers may not learn what one student did, so figures built from fewer than
`MIN_GROUP` students are withheld: a course with fewer enrolled students shows none,
and a lecture shows its student figures only if at least `MIN_GROUP` people were
counted together in one of them on some day.
"""

import uuid
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics.models import DailyMetric
from lecture_assistant.analytics.reports import Keyed, attendance, day_max, day_sum
from lecture_assistant.analytics.rollup import local_today
from lecture_assistant.analytics.schemas import CourseAnalytics, CourseLectureRow, CourseWeek
from lecture_assistant.courses.models import CourseEnrollment
from lecture_assistant.lectures.models import Lecture

MIN_GROUP = 5
# Daily distinct counts: any of them reaching MIN_GROUP makes a lecture reportable.
GROUP_METRICS = ("active_users", "live_viewers", "reviewing_students")


def _enough(days: dict[date, dict[str, float]]) -> bool:
    return any(day_max(days, metric) >= MIN_GROUP for metric in GROUP_METRICS)


def _weeks(days: dict[date, dict[str, float]], start: date, end: date) -> list[CourseWeek]:
    weeks: dict[date, list[dict[str, float]]] = defaultdict(list)
    day = start
    while day <= end:
        weeks[day - timedelta(days=day.weekday())].append(days.get(day, {}))
        day += timedelta(days=1)
    result = []
    for week_start, values in sorted(weeks.items()):
        total: dict[str, float] = defaultdict(float)
        for item in values:
            for metric, value in item.items():
                total[metric] += value
        result.append(
            CourseWeek(
                week_start=week_start,
                active_users=round(total["active_users"] / len(values), 1),
                live_hours=round(total["live_seconds"] / 3600, 2),
                notes_read=int(total["notes_read"]),
                flashcard_reviews=int(total["flashcard_reviews"]),
            )
        )
    return result


def _lecture_row(
    lecture: Lecture, days: dict[date, dict[str, float]], show: bool
) -> CourseLectureRow:
    lag = [
        values["publish_lag_minutes"] for values in days.values() if "publish_lag_minutes" in values
    ]
    enough = show and _enough(days)

    def figure(metric: str) -> int | None:
        return int(day_sum(days, metric)) if enough else None

    return CourseLectureRow(
        lecture_id=lecture.id,
        title=lecture.title,
        scheduled_start=lecture.scheduled_start,
        enough_data=enough,
        opens=figure("lecture_opens"),
        live_viewers=figure("live_viewers"),
        live_peak=int(day_max(days, "live_peak")) if enough else None,
        attendance_rate=attendance(days) if enough else None,
        notes_opened=figure("notes_opened"),
        notes_read=figure("notes_read"),
        flashcard_reviews=figure("flashcard_reviews"),
        publish_lag_minutes=lag[-1] if lag else None,
    )


async def course_analytics(
    db: AsyncSession, course_id: uuid.UUID, days: int, tz: str
) -> CourseAnalytics:
    end = await local_today(db, tz)
    start = end - timedelta(days=days - 1)
    lectures = list(
        await db.scalars(
            select(Lecture)
            .where(Lecture.course_id == course_id, Lecture.status != "archived")
            .order_by(Lecture.scheduled_start, Lecture.id)
        )
    )
    keys = [str(course_id), *(str(lecture.id) for lecture in lectures)]
    rows = await db.execute(
        select(
            DailyMetric.day,
            DailyMetric.scope,
            DailyMetric.key,
            DailyMetric.metric,
            DailyMetric.value,
        ).where(
            DailyMetric.day >= start,
            DailyMetric.day <= end,
            DailyMetric.scope.in_(("course", "lecture")),
            DailyMetric.key.in_(keys),
        )
    )
    scoped: dict[str, Keyed] = defaultdict(lambda: defaultdict(lambda: defaultdict(dict)))
    for day, scope, key, metric, value in rows:
        scoped[scope][key][day][metric] = value
    course = scoped["course"][str(course_id)]
    enrolled = await db.scalar(
        select(func.count())
        .select_from(CourseEnrollment)
        .where(CourseEnrollment.course_id == course_id, CourseEnrollment.status == "active")
    )
    show = (enrolled or 0) >= MIN_GROUP
    computed_at = await db.scalar(
        select(func.max(DailyMetric.computed_at)).where(DailyMetric.day == end)
    )

    def total(metric: str) -> int | None:
        return int(day_sum(course, metric)) if show else None

    return CourseAnalytics(
        course_id=course_id,
        from_day=start,
        to_day=end,
        computed_at=computed_at,
        min_group=MIN_GROUP,
        enrolled_students=enrolled or 0,
        enough_students=show,
        live_hours=round(day_sum(course, "live_seconds") / 3600, 2) if show else None,
        notes_read=total("notes_read"),
        flashcard_reviews=total("flashcard_reviews"),
        decks_completed=total("decks_completed"),
        weeks=_weeks(course, start, end) if show else [],
        lectures=[
            _lecture_row(lecture, scoped["lecture"][str(lecture.id)], show) for lecture in lectures
        ],
    )
