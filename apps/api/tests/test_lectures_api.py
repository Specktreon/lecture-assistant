import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import MakeUser
from tests.courses_support import World, at, create_lecture, random_id
from tests.helpers import audit, events


async def test_teacher_creates_lecture_and_students_see_it(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)

    lecture = await create_lecture(
        client, w.teacher, w.course_id, scheduled_end=at(2.05), description="Bases"
    )

    assert lecture["status"] == "scheduled"
    assert lecture["source_language"] == "fr"
    assert lecture["course_title"] == "Algèbre linéaire"
    assert lecture["viewer"] == {"can_manage": True}
    assert len(lecture["invite_token"]) >= 20
    listed = await client.get(f"/api/v1/courses/{w.course_id}/lectures", headers=w.student.headers)
    (seen,) = listed.json()["items"]
    assert seen["id"] == lecture["id"]
    assert seen["invite_token"] is None
    assert seen["viewer"] == {"can_manage": False}
    assert len(await audit(db, "lecture.created")) == 1
    (event,) = await events(db, "lecture.created")
    assert str(event.lecture_id) == lecture["id"]
    assert str(event.course_id) == w.course_id


async def test_lectures_are_listed_by_start_time(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    later = await create_lecture(client, w.teacher, w.course_id, days=9)
    sooner = await create_lecture(client, w.teacher, w.course_id, days=1)
    past = await create_lecture(client, w.teacher, w.course_id, days=-3)

    listed = await client.get(f"/api/v1/courses/{w.course_id}/lectures", headers=w.admin.headers)

    assert [lec["id"] for lec in listed.json()["items"]] == [past["id"], sooner["id"], later["id"]]
    course = await client.get(f"/api/v1/courses/{w.course_id}", headers=w.student.headers)
    assert course.json()["next_lecture"]["id"] == sooner["id"]


async def test_lecture_validation(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    url = f"/api/v1/courses/{w.course_id}/lectures"
    h = w.teacher.headers

    backwards = await client.post(
        url, json={"title": "L", "scheduled_start": at(2), "scheduled_end": at(1)}, headers=h
    )
    naive = await client.post(
        url, json={"title": "L", "scheduled_start": "2030-01-01T10:00"}, headers=h
    )
    language = await client.post(
        url, json={"title": "L", "scheduled_start": at(2), "source_language": "xx"}, headers=h
    )

    assert backwards.status_code == 422
    assert naive.status_code == 422
    assert language.status_code == 422
    assert language.json()["type"].endswith("unknown-language")


async def test_only_course_staff_create_lectures(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    body = {"title": "L", "scheduled_start": at(1)}
    url = f"/api/v1/courses/{w.course_id}/lectures"

    student = await client.post(url, json=body, headers=w.student.headers)
    other = await client.post(url, json=body, headers=w.other_teacher.headers)
    admin = await client.post(url, json=body, headers=w.admin.headers)

    assert student.status_code == 403
    assert other.status_code == 404
    assert admin.status_code == 201


async def test_read_update_and_archive_lecture(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture = await create_lecture(client, w.teacher, w.course_id)
    url = f"/api/v1/lectures/{lecture['id']}"

    assert (await client.get(url, headers=w.student.headers)).status_code == 200
    assert (await client.get(url, headers=w.outsider.headers)).status_code == 404
    assert (
        await client.patch(url, json={"title": "X"}, headers=w.student.headers)
    ).status_code == 403

    edited = await client.patch(
        url, json={"title": "Eigenvalues", "source_language": "en"}, headers=w.teacher.headers
    )
    assert edited.status_code == 200
    assert edited.json()["title"] == "Eigenvalues"
    (row,) = await audit(db, "lecture.updated")
    assert row.after == {"title": "Eigenvalues", "source_language": "en"}

    bad_end = await client.patch(
        url, json={"scheduled_end": lecture["scheduled_start"]}, headers=w.teacher.headers
    )
    assert bad_end.status_code == 422
    assert bad_end.json()["type"].endswith("invalid-schedule")

    archived = await client.delete(url, headers=w.teacher.headers)
    assert archived.status_code == 204
    assert (await client.get(url, headers=w.student.headers)).status_code == 404
    assert (await client.get(url, headers=w.teacher.headers)).json()["status"] == "archived"
    student_list = await client.get(
        f"/api/v1/courses/{w.course_id}/lectures?include_archived=true", headers=w.student.headers
    )
    assert student_list.json()["items"] == []
    staff_list = await client.get(
        f"/api/v1/courses/{w.course_id}/lectures?include_archived=true", headers=w.teacher.headers
    )
    assert [lec["status"] for lec in staff_list.json()["items"]] == ["archived"]
    locked = await client.patch(url, json={"title": "Y"}, headers=w.teacher.headers)
    assert locked.status_code == 409
    restored = await client.patch(url, json={"status": "scheduled"}, headers=w.teacher.headers)
    assert restored.status_code == 200
    assert len(await audit(db, "lecture.archived")) == 1


async def test_lecture_link_only_opens_for_members(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture = await create_lecture(client, w.teacher, w.course_id)
    url = f"/api/v1/lectures/by-token/{lecture['invite_token']}"

    member = await client.get(url, headers=w.student.headers)
    outsider = await client.get(url, headers=w.outsider.headers)
    unknown = await client.get("/api/v1/lectures/by-token/nope", headers=w.student.headers)

    assert member.status_code == 200
    assert member.json()["id"] == lecture["id"]
    assert outsider.status_code == 404
    assert unknown.status_code == 404
    # The link never enrolls anyone.
    course = await client.get(f"/api/v1/courses/{w.course_id}", headers=w.outsider.headers)
    assert course.status_code == 404


async def test_unknown_lecture_is_404(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    response = await client.get(f"/api/v1/lectures/{random_id()}", headers=w.admin.headers)
    assert response.status_code == 404
