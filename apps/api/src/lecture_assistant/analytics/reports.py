"""Admin dashboard data, read only from `daily_metrics` (blueprint section 11, ADR 0028).

Counts add up over the range. Distinct users cannot be added across days, so "active
users" in the KPI row are the trailing 7- and 30-day values on the last day, and weekly
or per-course figures are sums (or averages) of daily distinct counts.
"""

import statistics
import uuid
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics.models import DailyMetric
from lecture_assistant.analytics.rollup import local_today
from lecture_assistant.analytics.schemas import (
    AiStats,
    AnalyticsDashboard,
    CourseRow,
    JobRow,
    Kpis,
    LanguageRow,
    LearningStats,
    LectureRow,
    MaterialStats,
    TeacherStats,
    UserStats,
    Week,
)
from lecture_assistant.courses.models import Course
from lecture_assistant.lectures.models import Lecture

TOP = 10

Daily = dict[date, dict[str, float]]  # day -> metric -> value
Keyed = dict[str, dict[date, dict[str, float]]]  # key -> day -> metric -> value


def ratio(part: float, whole: float, *, scale: float = 100.0) -> float | None:
    return round(part / whole * scale, 1) if whole else None


def day_sum(days: dict[date, dict[str, float]], metric: str) -> float:
    return sum(values.get(metric, 0.0) for values in days.values())


def day_max(days: dict[date, dict[str, float]], metric: str) -> float:
    return max((values.get(metric, 0.0) for values in days.values()), default=0.0)


async def _load(db: AsyncSession, start: date, end: date) -> tuple[Daily, dict[str, Keyed]]:
    rows = await db.execute(
        select(
            DailyMetric.day,
            DailyMetric.scope,
            DailyMetric.key,
            DailyMetric.metric,
            DailyMetric.value,
        ).where(DailyMetric.day >= start, DailyMetric.day <= end)
    )
    platform: Daily = defaultdict(dict)
    scoped: dict[str, Keyed] = defaultdict(lambda: defaultdict(lambda: defaultdict(dict)))
    for day, scope, key, metric, value in rows:
        if scope == "platform":
            platform[day][metric] = value
        else:
            scoped[scope][key][day][metric] = value
    return platform, scoped


def _weeks(platform: Daily, start: date, end: date) -> list[Week]:
    weeks: dict[date, list[dict[str, float]]] = defaultdict(list)
    day = start
    while day <= end:
        weeks[day - timedelta(days=day.weekday())].append(platform.get(day, {}))
        day += timedelta(days=1)
    result = []
    for week_start, days in sorted(weeks.items()):
        total: dict[str, float] = defaultdict(float)
        for values in days:
            for metric, value in values.items():
                total[metric] += value
        result.append(
            Week(
                week_start=week_start,
                registrations=int(total["registrations"]),
                active_users=round(total["dau"] / len(days), 1),
                live_hours=round(total["live_seconds"] / 3600, 2),
                flashcard_reviews=int(total["flashcard_reviews"]),
                lectures_recorded=int(total["lectures_recorded"]),
            )
        )
    return result


def _jobs(jobs: Keyed) -> AiStats:
    rows = []
    tokens_in = tokens_out = 0.0
    for kind, days in sorted(jobs.items()):
        tokens_in += day_sum(days, "input_tokens")
        tokens_out += day_sum(days, "output_tokens")
        succeeded = day_sum(days, "succeeded")
        failed = day_sum(days, "failed")
        if not succeeded and not failed:
            continue
        # Daily medians, weighted by the jobs behind each one.
        weighted = [
            (values["duration_p50_s"], values.get("succeeded", 0.0))
            for values in days.values()
            if "duration_p50_s" in values
        ]
        weight = sum(w for _, w in weighted)
        rows.append(
            JobRow(
                kind=kind,
                succeeded=int(succeeded),
                failed=int(failed),
                success_rate=ratio(succeeded, succeeded + failed),
                median_seconds=round(sum(v * w for v, w in weighted) / weight, 1)
                if weight
                else None,
            )
        )
    return AiStats(jobs=rows, input_tokens=int(tokens_in), output_tokens=int(tokens_out))


async def _courses(db: AsyncSession, courses: Keyed) -> list[CourseRow]:
    ranked = sorted(
        courses.items(),
        key=lambda item: (day_sum(item[1], "active_users"), day_sum(item[1], "flashcard_reviews")),
        reverse=True,
    )[:TOP]
    ids = [uuid.UUID(key) for key, _ in ranked]
    titles = dict(
        (await db.execute(select(Course.id, Course.title).where(Course.id.in_(ids)))).all()
    )
    return [
        CourseRow(
            course_id=uuid.UUID(key),
            title=titles.get(uuid.UUID(key), ""),
            active_users=int(day_sum(days, "active_users")),
            live_hours=round(day_sum(days, "live_seconds") / 3600, 2),
            notes_read=int(day_sum(days, "notes_read")),
            flashcard_reviews=int(day_sum(days, "flashcard_reviews")),
        )
        for key, days in ranked
        if uuid.UUID(key) in titles
    ]


def attendance(days: dict[date, dict[str, float]]) -> float | None:
    rates = [
        values["live_viewers"] / values["enrolled"]
        for values in days.values()
        if values.get("enrolled") and values.get("live_viewers")
    ]
    return round(min(max(rates) * 100, 100.0), 1) if rates else None


async def _lectures(db: AsyncSession, lectures: Keyed) -> list[LectureRow]:
    ranked = sorted(
        lectures.items(),
        key=lambda item: (
            day_sum(item[1], "lecture_opens") + day_sum(item[1], "live_viewers"),
            day_sum(item[1], "flashcard_reviews"),
        ),
        reverse=True,
    )[: TOP * 2]
    ids = [uuid.UUID(key) for key, _ in ranked]
    info: dict[uuid.UUID, Any] = {
        row.id: row
        for row in await db.execute(
            select(Lecture.id, Lecture.title, Course.title.label("course_title"))
            .join(Course, Course.id == Lecture.course_id)
            .where(Lecture.id.in_(ids))
        )
    }
    rows = [
        LectureRow(
            lecture_id=uuid.UUID(key),
            course_title=info[uuid.UUID(key)].course_title,
            title=info[uuid.UUID(key)].title,
            opens=int(day_sum(days, "lecture_opens")),
            live_viewers=int(day_sum(days, "live_viewers")),
            live_peak=int(day_max(days, "live_peak")),
            attendance_rate=attendance(days),
            notes_opened=int(day_sum(days, "notes_opened")),
            flashcard_reviews=int(day_sum(days, "flashcard_reviews")),
        )
        for key, days in ranked
        if uuid.UUID(key) in info
    ]
    return [row for row in rows if row.opens or row.live_viewers or row.flashcard_reviews][:TOP]


async def dashboard(db: AsyncSession, days: int, tz: str) -> AnalyticsDashboard:
    end = await local_today(db, tz)
    start = end - timedelta(days=days - 1)
    platform, scoped = await _load(db, start, end)
    computed_at = await db.scalar(
        select(func.max(DailyMetric.computed_at)).where(DailyMetric.day == end)
    )

    def total(metric: str) -> float:
        return day_sum(platform, metric)

    last = platform[max(platform)] if platform else {}
    lag = [
        values["publish_lag_minutes"]
        for days_ in scoped["lecture"].values()
        for values in days_.values()
        if "publish_lag_minutes" in values
    ]
    ai = _jobs(scoped["job"])
    succeeded = sum(job.succeeded for job in ai.jobs)
    failed = sum(job.failed for job in ai.jobs)
    logins = total("logins") + total("failed_logins")

    return AnalyticsDashboard(
        from_day=start,
        to_day=end,
        computed_at=computed_at,
        kpis=Kpis(
            active_users_7d=int(last.get("wau", 0)),
            active_users_30d=int(last.get("mau", 0)),
            live_hours=round(total("live_seconds") / 3600, 2),
            materials_published=int(total("materials_published")),
            ai_success_rate=ratio(succeeded, succeeded + failed),
        ),
        weeks=_weeks(platform, start, end),
        users=UserStats(
            total=int(last.get("users_total", 0)),
            registrations=int(total("registrations")),
            average_session_minutes=ratio(
                total("session_seconds"), total("sessions_ended"), scale=1 / 60
            ),
            failed_login_rate=ratio(total("failed_logins"), logins),
        ),
        materials=MaterialStats(
            notes_opened=int(total("notes_opened")),
            notes_read=int(total("notes_read")),
            notes_read_rate=ratio(total("notes_read"), total("notes_opened")),
            summaries_viewed=int(total("summaries_viewed")),
            transcript_views=int(total("transcript_views")),
            flashcards_opened=int(total("flashcards_opened")),
        ),
        learning=LearningStats(
            flashcard_reviews=int(total("flashcard_reviews")),
            reviews_per_active_student=ratio(
                total("flashcard_reviews"), total("active_students"), scale=1
            ),
            decks_completed=int(total("decks_completed")),
            return_rate_7d=ratio(total("returned_7d"), total("return_viewers")),
        ),
        teachers=TeacherStats(
            lectures_recorded=int(total("lectures_recorded")),
            recording_hours=round(total("recording_seconds") / 3600, 2),
            transcripts_published=int(total("transcripts_published")),
            median_publish_lag_minutes=round(statistics.median(lag), 1) if lag else None,
            correction_rate=ratio(total("words_changed"), total("words_total")),
            recording_gaps=int(total("recording_gaps")),
        ),
        languages=sorted(
            (
                LanguageRow(
                    language=lang,
                    live_viewers=int(day_sum(days_, "live_viewers")),
                    switches_to=int(day_sum(days_, "switches_to")),
                )
                for lang, days_ in scoped["language"].items()
            ),
            key=lambda row: (-row.live_viewers, -row.switches_to, row.language),
        ),
        ai=ai,
        top_courses=await _courses(db, scoped["course"]),
        top_lectures=await _lectures(db, scoped["lecture"]),
    )
