"""GDPR export and account deletion (ADR 0029)."""

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.auth.models import Role, User, UserRole
from lecture_assistant.courses.models import CourseEnrollment
from tests.conftest import MakeUser
from tests.courses_support import World, create_lecture
from tests.fakes import FakeAuthProvider
from tests.helpers import audit, events
from tests.test_sessions_and_events import event

PASSWORD = "correct horse 1"  # what make_user gives every account


async def delete_me(
    client: httpx.AsyncClient, headers: dict[str, str], password: str
) -> httpx.Response:
    return await client.request(
        "DELETE", "/api/v1/me", headers=headers, json={"password": password}
    )


async def test_export_holds_my_profile_courses_and_activity(
    client: httpx.AsyncClient, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    sent = await client.post(
        "/api/v1/events",
        headers=w.student.headers,
        json={"events": [event("course.opened", properties={}, course_id=w.course_id)]},
    )
    assert sent.status_code in (200, 202), sent.text

    response = await client.get("/api/v1/me/export", headers=w.student.headers)

    assert response.status_code == 200, response.text
    assert 'filename="my-data.json"' in response.headers["content-disposition"]
    data = response.json()
    assert data["profile"]["email"] == w.student.email
    assert data["profile"]["roles"] == ["student"]
    (course,) = data["courses"]
    assert (course["title"], course["relation"]) == (w.course["title"], "student")
    assert str(w.teacher.id) not in response.text
    assert "course.opened" in [e["event_name"] for e in data["events"]]
    assert set(data) == {
        "exported_at",
        "profile",
        "courses",
        "sessions",
        "events",
        "flashcard_reviews",
    }


async def test_students_delete_their_account(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, auth: FakeAuthProvider
) -> None:
    w = await World.build(client, make_user)

    wrong = await delete_me(client, w.student.headers, "not my password")
    assert wrong.status_code == 403
    assert wrong.json()["type"].endswith("wrong-password")

    response = await delete_me(client, w.student.headers, PASSWORD)

    assert response.status_code == 204, response.text
    assert await db.get(User, w.student.id, populate_existing=True) is None
    assert w.student.email not in auth.users
    enrolled = await db.scalars(
        select(CourseEnrollment).where(CourseEnrollment.user_id == w.student.id)
    )
    assert list(enrolled) == []
    assert [e for e in await events(db) if e.user_id == w.student.id] == []
    (entry,) = await audit(db, "user.deleted")
    assert entry.target_id == str(w.student.id)
    assert entry.actor_id is None
    assert w.student.email not in str(entry.after)
    # The old access token no longer works.
    assert (await client.get("/api/v1/me", headers=w.student.headers)).status_code == 401
    login = await client.post(
        "/api/v1/auth/login", json={"email": w.student.email, "password": PASSWORD}
    )
    assert login.status_code == 401


async def test_teachers_content_stays_with_the_course(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture = await create_lecture(client, w.teacher, w.course_id)

    assert (await delete_me(client, w.teacher.headers, PASSWORD)).status_code == 204

    still = await client.get(f"/api/v1/lectures/{lecture['id']}", headers=w.admin.headers)
    assert still.status_code == 200


async def test_the_last_admin_cannot_delete_their_account(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    admin = await make_user(Role.ADMIN)

    refused = await delete_me(client, admin.headers, PASSWORD)

    assert refused.status_code == 409
    assert refused.json()["type"].endswith("last-admin")
    second = await make_user(Role.ADMIN)
    assert (await delete_me(client, admin.headers, PASSWORD)).status_code == 204
    roles = await db.scalars(select(UserRole.user_id).where(UserRole.role == "admin"))
    assert list(roles) == [second.id]
