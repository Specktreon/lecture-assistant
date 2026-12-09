"""Course analytics for teachers withhold groups under five (ADR 0029)."""

from datetime import timedelta

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics.models import DailyMetric
from lecture_assistant.analytics.rollup import local_today
from lecture_assistant.auth.models import Role
from tests.conftest import MakeUser
from tests.courses_support import World, create_lecture, join

TZ = "Europe/Paris"


async def test_teachers_see_course_figures_only_for_groups_of_five(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    busy = await create_lecture(client, w.teacher, w.course_id)
    quiet = await create_lecture(client, w.teacher, w.course_id, days=3)
    today = await local_today(db, TZ)
    yesterday = today - timedelta(days=1)

    def row(day: object, scope: str, key: str, metric: str, value: float) -> DailyMetric:
        return DailyMetric(day=day, scope=scope, key=key, metric=metric, value=value)

    db.add_all(
        [
            row(today, "course", w.course_id, "active_users", 6),
            row(today, "course", w.course_id, "live_seconds", 7200),
            row(yesterday, "course", w.course_id, "flashcard_reviews", 40),
            row(today, "lecture", busy["id"], "live_viewers", 6),
            row(today, "lecture", busy["id"], "lecture_opens", 9),
            row(today, "lecture", busy["id"], "live_peak", 5),
            row(yesterday, "lecture", busy["id"], "flashcard_reviews", 40),
            row(today, "lecture", quiet["id"], "active_users", 2),
            row(today, "lecture", quiet["id"], "lecture_opens", 3),
            row(today, "lecture", quiet["id"], "publish_lag_minutes", 42),
        ]
    )
    await db.commit()
    url = f"/api/v1/courses/{w.course_id}/analytics"

    # One enrolled student: nothing about students is shown.
    small = await client.get(url, headers=w.teacher.headers)
    assert small.status_code == 200, small.text
    body = small.json()
    assert (body["enrolled_students"], body["enough_students"]) == (1, False)
    assert body["live_hours"] is None
    assert body["weeks"] == []
    assert all(not lecture["enough_data"] for lecture in body["lectures"])
    assert body["lectures"][1]["publish_lag_minutes"] == 42  # the teacher's own work

    for _ in range(4):
        student = await make_user(Role.STUDENT)
        assert (await join(client, student, w.course["join_code"])).status_code == 200

    body = (await client.get(url, headers=w.teacher.headers)).json()
    assert (body["enrolled_students"], body["enough_students"]) == (5, True)
    assert body["live_hours"] == 2
    assert body["flashcard_reviews"] == 40
    shown, hidden = body["lectures"]
    assert shown["lecture_id"] == busy["id"]
    assert (shown["enough_data"], shown["opens"], shown["flashcard_reviews"]) == (True, 9, 40)
    assert (hidden["enough_data"], hidden["opens"]) == (False, None)

    assert (await client.get(url, headers=w.admin.headers)).status_code == 200
    assert (await client.get(url, headers=w.student.headers)).status_code == 403
    assert (await client.get(url, headers=w.outsider.headers)).status_code == 404
    assert (await client.get(url, headers=w.other_teacher.headers)).status_code == 404
