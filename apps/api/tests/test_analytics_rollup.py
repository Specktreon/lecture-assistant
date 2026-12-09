"""Analytics rollups, the admin dashboard and a student's own activity (Milestone J)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics.activity import streak
from lecture_assistant.analytics.models import AnalyticsEvent, DailyMetric, UserSession
from lecture_assistant.analytics.rollup import local_today, rollup_day, words_changed
from lecture_assistant.auth.models import Role, User
from lecture_assistant.courses.models import Course, CourseEnrollment
from lecture_assistant.jobs.models import ProcessingJob
from lecture_assistant.lectures.models import Lecture
from lecture_assistant.live.models import RecordingSession
from lecture_assistant.materials.models import (
    Flashcard,
    FlashcardReview,
    GenerationRun,
    Material,
)
from lecture_assistant.transcripts.models import Transcript, TranscriptSegment
from tests.conftest import MakeUser

TZ = "Europe/Paris"  # UTC+1 in December
DAY = date(2026, 12, 7)  # local day under test: 2026-12-06 23:00Z to 2026-12-07 23:00Z


def at(day: int, hour: int, minute: int = 0, month: int = 12) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=UTC)


async def ensure_partitions(db: AsyncSession) -> None:
    for month in (date(2026, 11, 1), date(2026, 12, 1)):
        await db.execute(
            text("select public.ensure_analytics_partition(cast(:m as date))"), {"m": month}
        )


def event(name: str, user: uuid.UUID | None, when: datetime, **extra: Any) -> AnalyticsEvent:
    category = "auth" if name.startswith("auth.") else "usage"
    return AnalyticsEvent(
        event_id=str(uuid.uuid4()),
        event_name=name,
        category=category,
        occurred_at=when,
        user_id=user,
        lecture_id=extra.pop("lecture_id", None),
        properties=extra,
    )


async def seeded_day(db: AsyncSession, make_user: MakeUser) -> dict[str, Any]:
    """One lecture day with known numbers (see the assertions)."""
    await ensure_partitions(db)
    a = await make_user(Role.STUDENT)
    b = await make_user(Role.STUDENT)
    c = await make_user(Role.STUDENT)
    teacher = await make_user(Role.TEACHER)
    for user, created in (
        (a, at(7, 9)),
        (b, at(7, 9)),
        (c, at(1, 9, month=11)),
        (teacher, at(1, 8)),
    ):
        await db.execute(update(User).where(User.id == user.id).values(created_at=created))

    course = Course(title="Algèbre", join_code="ALG-TEST1")
    db.add(course)
    await db.flush()
    lecture = Lecture(
        course_id=course.id,
        title="Espaces vectoriels",
        scheduled_start=at(7, 9),
        source_language="fr",
        invite_token="tok-analytics",
        transcript_published_at=at(7, 10, 50),
        materials_published_at=at(7, 11),
    )
    db.add(lecture)
    await db.flush()
    for user in (a, b):
        db.add(CourseEnrollment(course_id=course.id, user_id=user.id))
    db.add(CourseEnrollment(course_id=course.id, user_id=c.id, status="removed"))

    db.add(
        RecordingSession(
            lecture_id=lecture.id,
            status="ended",
            started_at=at(7, 9),
            ended_at=at(7, 9, 50),
            consent_confirmed_at=at(7, 9),
            asr_provider="replay",
            language="fr",
            duration_ms=3_000_000,
            gaps=[{"from_seq": 10, "to_seq": 12}],
        )
    )
    final = Transcript(lecture_id=lecture.id, kind="final", is_current=False)
    db.add(final)
    await db.flush()
    corrected = Transcript(
        lecture_id=lecture.id, kind="corrected", based_on_id=final.id, is_current=True
    )
    db.add(corrected)
    await db.flush()
    db.add(TranscriptSegment(transcript_id=final.id, seq=0, start_ms=0, end_ms=1, text="a b c d"))
    db.add(
        TranscriptSegment(transcript_id=corrected.id, seq=0, start_ms=0, end_ms=1, text="a x c d")
    )

    deck = Material(lecture_id=lecture.id, kind="flashcards", language="fr")
    db.add(deck)
    await db.flush()
    cards = [
        Flashcard(deck_id=deck.id, position=i, question="q", answer="r", status=status)
        for i, status in enumerate(("approved", "approved", "rejected"))
    ]
    db.add_all(cards)
    await db.flush()

    def review(user: uuid.UUID, card: Flashcard, when: datetime) -> FlashcardReview:
        return FlashcardReview(
            user_id=user,
            flashcard_id=card.id,
            rating="good",
            reviewed_at=when,
            due_at=when + timedelta(days=1),
            interval_days=1,
            ease=2.5,
            reps=1,
        )

    db.add_all(
        [
            review(a.id, cards[0], at(6, 12)),  # the day before
            review(a.id, cards[1], at(7, 12)),  # completes the deck
            review(b.id, cards[0], at(7, 12)),
        ]
    )

    db.add_all(
        [
            UserSession(
                user_id=a.id,
                started_at=at(7, 10),
                last_seen_at=at(7, 10, 30),
                ended_at=at(7, 10, 30),
                end_reason="logout",
            ),
            UserSession(user_id=b.id, started_at=at(7, 11), last_seen_at=at(7, 11, 10)),
            UserSession(
                user_id=teacher.id,
                started_at=at(1, 8),
                last_seen_at=at(1, 9),
                ended_at=at(1, 9),
                end_reason="logout",
            ),
        ]
    )
    db.add_all(
        [
            event("auth.login_succeeded", a.id, at(7, 10)),
            event("auth.login_succeeded", b.id, at(7, 11)),
            event("auth.login_failed", None, at(7, 11)),
            event(
                "live.heartbeat",
                a.id,
                at(7, 10, 1),
                lecture_id=lecture.id,
                visible_s=60,
                language="ar",
            ),
            event(
                "live.heartbeat",
                a.id,
                at(7, 10, 2),
                lecture_id=lecture.id,
                visible_s=60,
                language="ar",
            ),
            event("live.heartbeat", b.id, at(7, 10, 1), lecture_id=lecture.id, visible_s=60),
            event("notes.opened", a.id, at(7, 12), lecture_id=lecture.id),
            event(
                "notes.read", a.id, at(7, 12, 5), lecture_id=lecture.id, seconds=45, scroll_pct=80
            ),
            event(
                "notes.read", b.id, at(7, 12, 5), lecture_id=lecture.id, seconds=10, scroll_pct=5
            ),
            event(
                "transcript.language_changed",
                a.id,
                at(7, 10),
                lecture_id=lecture.id,
                **{"from": "fr", "to": "ar", "context": "live"},
            ),
            # 00:30 local on the 7th counts; 00:30 local on the 8th does not.
            event("lecture.opened", a.id, at(6, 23, 30), lecture_id=lecture.id),
            event("lecture.opened", a.id, at(7, 23, 30), lecture_id=lecture.id),
            # A week earlier: a and c watched live; only a came back since.
            event(
                "live.heartbeat", a.id, at(30, 10, month=11), lecture_id=lecture.id, visible_s=60
            ),
            event(
                "live.heartbeat", c.id, at(30, 10, month=11), lecture_id=lecture.id, visible_s=60
            ),
        ]
    )
    db.add_all(
        [
            ProcessingJob(
                lecture_id=lecture.id,
                kind="final_transcript",
                status="succeeded",
                started_at=at(7, 10),
                finished_at=at(7, 10, 2),
            ),
            ProcessingJob(
                lecture_id=lecture.id,
                kind="translate_transcript",
                status="failed",
                started_at=at(7, 10, 2),
                finished_at=at(7, 10, 3),
            ),
            GenerationRun(
                lecture_id=lecture.id,
                model="fake-llm",
                prompt_version="m2",
                status="succeeded",
                input_tokens=100,
                output_tokens=50,
                finished_at=at(7, 10, 5),
            ),
        ]
    )
    await db.commit()
    return {"course": course.id, "lecture": lecture.id, "a": a, "b": b}


async def metrics(db: AsyncSession, scope: str, key: str = "") -> dict[str, float]:
    rows = await db.execute(
        select(DailyMetric.metric, DailyMetric.value).where(
            DailyMetric.day == DAY, DailyMetric.scope == scope, DailyMetric.key == key
        )
    )
    return dict(rows.all())


async def test_a_day_rolls_up_from_events_and_domain_tables(
    *, db: AsyncSession, make_user: MakeUser
) -> None:
    seed = await seeded_day(db, make_user)
    count = await rollup_day(db, DAY, TZ)
    await db.commit()

    platform = await metrics(db, "platform")
    assert {
        name: platform[name]
        for name in (
            "users_total",
            "registrations",
            "dau",
            "wau",
            "mau",
            "active_students",
            "sessions",
            "sessions_ended",
            "session_seconds",
            "logins",
            "failed_logins",
            "lectures_recorded",
            "recording_seconds",
            "transcripts_published",
            "materials_published",
            "flashcard_reviews",
            "reviewing_students",
            "decks_completed",
            "return_viewers",
            "returned_7d",
            "words_total",
            "words_changed",
            "recording_gaps",
        )
    } == {
        "users_total": 4,
        "registrations": 2,
        "dau": 2,
        "wau": 3,
        "mau": 3,
        "active_students": 2,
        "sessions": 2,
        "sessions_ended": 1,
        "session_seconds": 1800,
        "logins": 2,
        "failed_logins": 1,
        "lectures_recorded": 1,
        "recording_seconds": 3000,
        "transcripts_published": 1,
        "materials_published": 1,
        "flashcard_reviews": 2,
        "reviewing_students": 2,
        "decks_completed": 1,
        "return_viewers": 2,
        "returned_7d": 1,
        "words_total": 4,
        "words_changed": 1,
        "recording_gaps": 1,
    }

    lecture = await metrics(db, "lecture", str(seed["lecture"]))
    assert lecture["live_seconds"] == 180
    assert (lecture["live_viewers"], lecture["live_peak"], lecture["live_average"]) == (2, 2, 1.5)
    assert lecture["enrolled"] == 2  # the removed student does not count
    assert lecture["lecture_opens"] == 1  # the local-day boundary is respected
    assert (lecture["notes_opened"], lecture["notes_read"]) == (1, 1)
    assert lecture["language_switches"] == 1
    assert lecture["publish_lag_minutes"] == 60
    assert (lecture["flashcard_reviews"], lecture["decks_completed"]) == (2, 1)

    course = await metrics(db, "course", str(seed["course"]))
    assert (course["live_seconds"], course["flashcard_reviews"], course["decks_completed"]) == (
        180,
        2,
        1,
    )
    assert await metrics(db, "language", "ar") == {"live_viewers": 1, "switches_to": 1}
    assert await metrics(db, "job", "final_transcript") == {
        "succeeded": 1,
        "duration_p50_s": 120,
    }
    assert await metrics(db, "job", "translate_transcript") == {"failed": 1}
    assert await metrics(db, "job", "generate_materials") == {
        "input_tokens": 100,
        "output_tokens": 50,
    }

    # Running it again replaces the day instead of adding to it.
    assert await rollup_day(db, DAY, TZ) == count
    await db.commit()
    assert (await metrics(db, "platform"))["dau"] == 2


async def test_rollups_hold_no_personal_data(*, db: AsyncSession, make_user: MakeUser) -> None:
    seed = await seeded_day(db, make_user)
    await rollup_day(db, DAY, TZ)
    keys = set((await db.execute(select(DailyMetric.key))).scalars())
    users = {str(seed["a"].id), str(seed["b"].id), seed["a"].email, seed["b"].email}
    assert not keys & users


def test_words_changed_counts_replaced_and_removed_words() -> None:
    assert words_changed(["a", "b", "c", "d"], ["a", "x", "c", "d"]) == 1
    assert words_changed(["a", "b", "c", "d"], ["a", "b", "c", "d", "e"]) == 0
    assert words_changed(["a", "b", "c", "d"], ["a", "d"]) == 2


def test_a_streak_counts_consecutive_days_up_to_today() -> None:
    today = date(2026, 12, 9)
    days = {today, today - timedelta(days=1), today - timedelta(days=3)}
    assert streak(days, today) == 2
    assert streak(days - {today}, today) == 1  # today may still come
    assert streak(set(), today) == 0


async def test_the_dashboard_reads_the_rollups(
    *, client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    admin = await make_user(Role.ADMIN)
    student = await make_user(Role.STUDENT)
    today = await local_today(db, TZ)
    course = Course(title="Analyse", join_code="ANA-TEST1")
    db.add(course)
    await db.flush()
    lecture = Lecture(
        course_id=course.id,
        title="Suites",
        scheduled_start=at(7, 9),
        source_language="fr",
        invite_token="tok-dash",
    )
    db.add(lecture)
    await db.flush()

    def row(day: date, scope: str, metric: str, value: float, key: str = "") -> DailyMetric:
        return DailyMetric(day=day, scope=scope, key=key, metric=metric, value=value)

    yesterday = today - timedelta(days=1)
    db.add_all(
        [
            row(yesterday, "platform", "dau", 4),
            row(today, "platform", "dau", 2),
            row(today, "platform", "wau", 5),
            row(today, "platform", "mau", 9),
            row(today, "platform", "users_total", 12),
            row(today, "platform", "live_seconds", 7200),
            row(today, "platform", "notes_opened", 4),
            row(today, "platform", "notes_read", 3),
            row(today, "platform", "logins", 9),
            row(today, "platform", "failed_logins", 1),
            row(today, "platform", "flashcard_reviews", 30),
            row(today, "platform", "active_students", 6),
            row(today, "platform", "words_total", 200),
            row(today, "platform", "words_changed", 10),
            row(today, "job", "succeeded", 3, "final_transcript"),
            row(today, "job", "failed", 1, "final_transcript"),
            row(today, "job", "duration_p50_s", 90, "final_transcript"),
            row(today, "language", "live_viewers", 3, "ar"),
            row(today, "course", "active_users", 5, str(course.id)),
            row(today, "lecture", "lecture_opens", 7, str(lecture.id)),
            row(today, "lecture", "live_viewers", 3, str(lecture.id)),
            row(today, "lecture", "enrolled", 4, str(lecture.id)),
            row(today, "lecture", "publish_lag_minutes", 45, str(lecture.id)),
            # Outside the range: ignored.
            row(today - timedelta(days=40), "platform", "live_seconds", 99_999),
        ]
    )
    await db.commit()

    response = await client.get("/api/v1/admin/analytics/dashboard?days=30", headers=admin.headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["to_day"] == today.isoformat()
    assert body["kpis"] == {
        "active_users_7d": 5,
        "active_users_30d": 9,
        "live_hours": 2.0,
        "materials_published": 0,
        "ai_success_rate": 75.0,
    }
    assert body["users"]["total"] == 12
    assert body["users"]["failed_login_rate"] == 10.0
    assert body["materials"]["notes_read_rate"] == 75.0
    assert body["learning"]["reviews_per_active_student"] == 5.0
    assert body["teachers"]["correction_rate"] == 5.0
    assert body["teachers"]["median_publish_lag_minutes"] == 45
    assert body["ai"]["jobs"] == [
        {
            "kind": "final_transcript",
            "succeeded": 3,
            "failed": 1,
            "success_rate": 75.0,
            "median_seconds": 90.0,
        },
    ]
    assert body["languages"] == [{"language": "ar", "live_viewers": 3, "switches_to": 0}]
    assert body["top_courses"][0]["title"] == "Analyse"
    top = body["top_lectures"][0]
    assert (top["title"], top["course_title"], top["opens"], top["attendance_rate"]) == (
        "Suites",
        "Analyse",
        7,
        75.0,
    )
    assert body["weeks"][-1]["live_hours"] == 2.0

    forbidden = await client.get("/api/v1/admin/analytics/dashboard", headers=student.headers)
    assert forbidden.status_code == 403
    too_long = await client.get("/api/v1/admin/analytics/dashboard?days=400", headers=admin.headers)
    assert too_long.status_code == 422


async def test_students_see_and_download_only_their_own_activity(
    *, client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    seed = await seeded_day(db, make_user)
    a, b = seed["a"], seed["b"]

    response = await client.get("/api/v1/me/activity", headers=a.headers)
    assert response.status_code == 200, response.text
    mine = response.json()
    # Three minutes live (two on the day, one a week before), one read, two ratings.
    assert (mine["live_minutes"], mine["lectures_attended"]) == (3.0, 1)
    assert (mine["notes_read"], mine["flashcard_reviews"]) == (1, 2)
    assert len(mine["days"]) == 30
    assert mine["courses"][0]["title"] == "Algèbre"
    assert mine["cards_due"] == 2  # both ratings are due a day later, long past

    other = (await client.get("/api/v1/me/activity", headers=b.headers)).json()
    assert (other["notes_read"], other["flashcard_reviews"]) == (0, 1)

    download = await client.get("/api/v1/me/activity/export", headers=a.headers)
    assert download.status_code == 200
    assert "attachment" in download.headers["content-disposition"]
    data = download.json()
    assert {e["event_name"] for e in data["events"]} >= {"live.heartbeat", "notes.read"}
    assert len(data["flashcard_reviews"]) == 2
    assert str(b.id) not in download.text
