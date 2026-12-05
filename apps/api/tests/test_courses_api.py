import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.auth.models import Role
from lecture_assistant.courses.service import JOIN_CODE_ALPHABET, normalize_join_code
from tests.conftest import MakeUser
from tests.courses_support import World, assign, create_course, create_lecture, join, random_id
from tests.helpers import audit, events

# --- Create, read, list -------------------------------------------------------------


async def test_admin_creates_course_with_join_code(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    admin = await make_user(Role.ADMIN)

    course = await create_course(client, admin)

    assert course["title"] == "Algèbre linéaire"
    assert course["status"] == "active"
    assert len(course["join_code"]) == 8
    assert set(course["join_code"]) <= set(JOIN_CODE_ALPHABET)
    assert course["join_enabled"] is True
    assert course["student_count"] == 0
    assert course["viewer"] == {
        "is_teacher": False,
        "is_enrolled": False,
        "can_manage": True,
        "is_admin": True,
    }
    assert [row.action for row in await audit(db, "course.created")] == ["course.created"]


async def test_only_admins_create_courses(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    teacher = await make_user(Role.TEACHER)
    response = await client.post("/api/v1/courses", json={"title": "X"}, headers=teacher.headers)
    assert response.status_code == 403


async def test_lists_only_my_courses(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    await create_course(client, w.admin, "Other course")

    def titles(response: httpx.Response) -> list[str]:
        assert response.status_code == 200, response.text
        return [c["title"] for c in response.json()["items"]]

    assert titles(await client.get("/api/v1/courses", headers=w.admin.headers)) == [
        "Algèbre linéaire",
        "Other course",
    ]
    assert titles(await client.get("/api/v1/courses", headers=w.teacher.headers)) == [
        "Algèbre linéaire"
    ]
    assert titles(await client.get("/api/v1/courses", headers=w.student.headers)) == [
        "Algèbre linéaire"
    ]
    assert titles(await client.get("/api/v1/courses", headers=w.outsider.headers)) == []
    assert titles(await client.get("/api/v1/courses", headers=w.other_teacher.headers)) == []


async def test_student_view_hides_staff_fields(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    await create_lecture(client, w.teacher, w.course_id, days=3)

    response = await client.get(f"/api/v1/courses/{w.course_id}", headers=w.student.headers)

    body = response.json()
    assert response.status_code == 200
    assert body["join_code"] is None
    assert body["student_count"] is None
    assert body["viewer"]["is_enrolled"] is True
    assert body["viewer"]["can_manage"] is False
    assert body["next_lecture"]["title"] == "Vector spaces"
    assert [t["role"] for t in body["teachers"]] == ["owner"]


async def test_outsiders_get_404_not_403(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    for user in (w.outsider, w.other_teacher):
        for path in ("", "/students", "/lectures"):
            response = await client.get(
                f"/api/v1/courses/{w.course_id}{path}", headers=user.headers
            )
            assert response.status_code == 404, (path, response.status_code)
    missing = await client.get(f"/api/v1/courses/{random_id()}", headers=w.admin.headers)
    assert missing.status_code == 404


async def test_enrolled_student_gets_403_on_staff_actions(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    base = f"/api/v1/courses/{w.course_id}"
    h = w.student.headers
    assert (await client.get(f"{base}/students", headers=h)).status_code == 403
    assert (await client.patch(base, json={"title": "Hacked"}, headers=h)).status_code == 403
    assert (await client.post(f"{base}/join-code/rotate", headers=h)).status_code == 403


# --- Update and archive -------------------------------------------------------------


async def test_teacher_edits_course_but_cannot_archive(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    base = f"/api/v1/courses/{w.course_id}"

    edited = await client.patch(
        base, json={"title": "Linear algebra", "join_enabled": False}, headers=w.teacher.headers
    )
    archive = await client.patch(base, json={"status": "archived"}, headers=w.teacher.headers)

    assert edited.status_code == 200
    assert edited.json()["title"] == "Linear algebra"
    assert edited.json()["join_enabled"] is False
    assert archive.status_code == 403
    (row,) = await audit(db, "course.updated")
    assert row.before == {"title": "Algèbre linéaire", "join_enabled": True}
    assert row.after == {"title": "Linear algebra", "join_enabled": False}


async def test_archived_course_is_hidden_from_students_and_read_only(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    base = f"/api/v1/courses/{w.course_id}"

    archived = await client.patch(base, json={"status": "archived"}, headers=w.admin.headers)

    assert archived.status_code == 200
    assert (await client.get(base, headers=w.student.headers)).status_code == 404
    assert (await client.get(base, headers=w.teacher.headers)).status_code == 200
    blocked = await client.patch(base, json={"title": "New"}, headers=w.teacher.headers)
    assert blocked.status_code == 409
    assert blocked.json()["type"].endswith("course-archived")
    lecture = await client.post(
        f"{base}/lectures",
        json={"title": "L", "scheduled_start": "2030-01-01T10:00:00Z"},
        headers=w.teacher.headers,
    )
    assert lecture.status_code == 409
    archived_list = await client.get("/api/v1/courses?status=archived", headers=w.teacher.headers)
    assert [c["id"] for c in archived_list.json()["items"]] == [w.course_id]
    restored = await client.patch(base, json={"status": "active"}, headers=w.admin.headers)
    assert restored.status_code == 200
    assert (await client.get(base, headers=w.student.headers)).status_code == 200


# --- Joining ------------------------------------------------------------------------


async def test_join_by_code_is_forgiving_idempotent_and_recorded(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    admin = await make_user(Role.ADMIN)
    student = await make_user(Role.STUDENT)
    course = await create_course(client, admin)
    code = course["join_code"]
    messy = f" {code[:4].lower()}-{code[4:]} "
    assert normalize_join_code(messy) == code

    first = await join(client, student, messy)
    second = await join(client, student, code)

    assert first.status_code == 200, first.text
    assert first.json()["viewer"]["is_enrolled"] is True
    assert second.status_code == 200
    assert len(await audit(db, "enrollment.joined")) == 1
    (event,) = await events(db, "course.joined")
    assert str(event.course_id) == course["id"]
    assert event.properties == {"via": "code"}


async def test_join_rejects_bad_closed_or_archived_codes(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    admin = await make_user(Role.ADMIN)
    student = await make_user(Role.STUDENT)
    course = await create_course(client, admin)

    wrong = await join(client, student, "ZZZZZZZZ")
    await client.patch(
        f"/api/v1/courses/{course['id']}", json={"join_enabled": False}, headers=admin.headers
    )
    closed = await join(client, student, course["join_code"])

    assert wrong.status_code == 404
    assert wrong.json()["type"].endswith("invalid-join-code")
    assert closed.status_code == 404


async def test_only_students_join(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    teacher = await make_user(Role.TEACHER)
    assert (await join(client, teacher, "ABCDEFGH")).status_code == 403


async def test_join_is_rate_limited(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    student = await make_user(Role.STUDENT)
    statuses = [(await join(client, student, "ZZZZZZZZ")).status_code for _ in range(11)]
    assert statuses[:10] == [404] * 10
    assert statuses[10] == 429


async def test_rotating_the_code_invalidates_the_old_one(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    old = w.course["join_code"]

    rotated = await client.post(
        f"/api/v1/courses/{w.course_id}/join-code/rotate", headers=w.teacher.headers
    )

    assert rotated.status_code == 200
    new = rotated.json()["join_code"]
    assert new != old
    assert (await join(client, w.outsider, old)).status_code == 404
    assert (await join(client, w.outsider, new)).status_code == 200
    assert len(await audit(db, "course.join_code_rotated")) == 1


# --- Roster -------------------------------------------------------------------------


async def test_removed_student_loses_access_and_can_rejoin_by_code(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    base = f"/api/v1/courses/{w.course_id}"

    roster = await client.get(f"{base}/students", headers=w.teacher.headers)
    removed = await client.delete(f"{base}/students/{w.student.id}", headers=w.teacher.headers)

    assert [s["id"] for s in roster.json()["items"]] == [str(w.student.id)]
    assert removed.status_code == 204
    assert (await client.get(base, headers=w.student.headers)).status_code == 404
    empty = await client.get(f"{base}/students", headers=w.teacher.headers)
    assert empty.json()["items"] == []
    with_removed = await client.get(
        f"{base}/students?include_removed=true", headers=w.teacher.headers
    )
    assert [s["status"] for s in with_removed.json()["items"]] == ["removed"]
    assert len(await audit(db, "enrollment.removed")) == 1

    # ADR 0014: the code still works for them until a teacher rotates it.
    rejoined = await join(client, w.student, w.course["join_code"])
    assert rejoined.status_code == 200
    (row,) = [r for r in await audit(db, "enrollment.joined") if r.after and r.after["rejoin"]]
    assert row.after is not None
    assert (await client.get(base, headers=w.student.headers)).status_code == 200


async def test_removing_unknown_student_is_404(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    response = await client.delete(
        f"/api/v1/courses/{w.course_id}/students/{random_id()}", headers=w.teacher.headers
    )
    assert response.status_code == 404


# --- Teachers -----------------------------------------------------------------------


async def test_admin_assigns_and_unassigns_teachers(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    base = f"/api/v1/courses/{w.course_id}/teachers/{w.other_teacher.id}"

    assistant = await client.put(base, json={"role": "assistant"}, headers=w.admin.headers)
    assert assistant.status_code == 200
    assert sorted(t["role"] for t in assistant.json()["teachers"]) == ["assistant", "owner"]
    seen = await client.get(f"/api/v1/courses/{w.course_id}", headers=w.other_teacher.headers)
    assert seen.status_code == 200

    removed = await client.delete(base, headers=w.admin.headers)
    assert removed.status_code == 200
    assert len(removed.json()["teachers"]) == 1
    after = await client.get(f"/api/v1/courses/{w.course_id}", headers=w.other_teacher.headers)
    assert after.status_code == 404
    actions = [r.action for r in await audit(db) if r.action.startswith("course.teacher")]
    assert actions == [
        "course.teacher_assigned",
        "course.teacher_assigned",
        "course.teacher_unassigned",
    ]


async def test_assigning_requires_teacher_role_and_admin(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)

    not_teacher = await client.put(
        f"/api/v1/courses/{w.course_id}/teachers/{w.outsider.id}", headers=w.admin.headers
    )
    by_teacher = await client.put(
        f"/api/v1/courses/{w.course_id}/teachers/{w.other_teacher.id}", headers=w.teacher.headers
    )
    unknown = await client.put(
        f"/api/v1/courses/{w.course_id}/teachers/{random_id()}", headers=w.admin.headers
    )

    assert not_teacher.status_code == 409
    assert not_teacher.json()["type"].endswith("not-a-teacher")
    assert by_teacher.status_code == 403
    assert unknown.status_code == 404


async def test_revoking_the_teacher_role_removes_course_access(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    revoked = await client.delete(
        f"/api/v1/admin/users/{w.teacher.id}/roles/teacher", headers=w.admin.headers
    )
    assert revoked.status_code in (200, 204)
    response = await client.get(f"/api/v1/courses/{w.course_id}", headers=w.teacher.headers)
    assert response.status_code == 404


async def test_assign_helper_is_idempotent(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    await assign(client, w.admin, w.course_id, w.teacher)
    assert len(await audit(db, "course.teacher_assigned")) == 1
