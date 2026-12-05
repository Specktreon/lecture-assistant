"""Shared setup for course and lecture API tests."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from lecture_assistant.auth.models import Role
from tests.conftest import AppUser, MakeUser


async def create_course(
    client: httpx.AsyncClient, admin: AppUser, title: str = "Algèbre linéaire"
) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/courses", json={"title": title, "code": "MATH101"}, headers=admin.headers
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def assign(
    client: httpx.AsyncClient, admin: AppUser, course_id: str, teacher: AppUser
) -> None:
    response = await client.put(
        f"/api/v1/courses/{course_id}/teachers/{teacher.id}", headers=admin.headers
    )
    assert response.status_code == 200, response.text


async def join(client: httpx.AsyncClient, student: AppUser, code: str) -> httpx.Response:
    return await client.post("/api/v1/courses/join", json={"code": code}, headers=student.headers)


def at(days: float) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


async def create_lecture(
    client: httpx.AsyncClient, teacher: AppUser, course_id: str, days: float = 2, **extra: Any
) -> dict[str, Any]:
    body = {"title": "Vector spaces", "scheduled_start": at(days), **extra}
    response = await client.post(
        f"/api/v1/courses/{course_id}/lectures", json=body, headers=teacher.headers
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


class World:
    """One course with an admin, an assigned teacher, an enrolled student and outsiders."""

    admin: AppUser
    teacher: AppUser
    other_teacher: AppUser
    student: AppUser
    outsider: AppUser
    course: dict[str, Any]
    course_id: str

    @classmethod
    async def build(cls, client: httpx.AsyncClient, make_user: MakeUser) -> "World":
        w = cls()
        w.admin = await make_user(Role.ADMIN)
        w.teacher = await make_user(Role.TEACHER)
        w.other_teacher = await make_user(Role.TEACHER)
        w.student = await make_user(Role.STUDENT)
        w.outsider = await make_user(Role.STUDENT)
        w.course = await create_course(client, w.admin)
        w.course_id = w.course["id"]
        await assign(client, w.admin, w.course_id, w.teacher)
        assert (await join(client, w.student, w.course["join_code"])).status_code == 200
        return w


def random_id() -> uuid.UUID:
    return uuid.uuid4()
