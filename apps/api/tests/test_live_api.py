import asyncio
import uuid
from datetime import timedelta

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics.service import now_utc
from lecture_assistant.live.models import RecordingSession
from lecture_assistant.live.service import live_transcript, redeem_ticket, ticket_hash
from lecture_assistant.transcripts.models import TranscriptSegment
from tests.conftest import MakeUser
from tests.courses_support import World, create_lecture
from tests.helpers import audit
from tests.live_support import recording, start


async def test_teacher_starts_a_recording_with_consent(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture = await create_lecture(client, w.teacher, w.course_id, days=0)

    response = await start(client, w.teacher, lecture["id"], device_info={"platform": "iOS"})

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["session"]["status"] == "live"
    assert body["session"]["language"] == "fr"
    assert body["session"]["asr_provider"] == "replay"
    assert body["ingest_url"] == "ws://localhost:8001"
    assert len(body["ticket"]) >= 40
    row = await db.get(RecordingSession, uuid.UUID(body["session"]["id"]))
    assert row is not None
    assert row.ticket_hash == ticket_hash(body["ticket"])  # only the hash is stored
    assert row.consent_confirmed_at is not None
    (entry,) = await audit(db, "recording.started")
    assert entry.after == {"session_id": body["session"]["id"], "consent_confirmed": True}


async def test_consent_is_required(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture = await create_lecture(client, w.teacher, w.course_id, days=0)

    response = await start(client, w.teacher, lecture["id"], consent_confirmed=False)
    missing = await client.post(
        f"/api/v1/lectures/{lecture['id']}/recording-sessions", json={}, headers=w.teacher.headers
    )

    assert response.status_code == 422
    assert missing.status_code == 422
    assert await audit(db, "recording.started") == []


async def test_who_may_record(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture = await create_lecture(client, w.teacher, w.course_id, days=0)

    assert (await start(client, w.student, lecture["id"])).status_code == 403
    assert (await start(client, w.outsider, lecture["id"])).status_code == 404
    assert (await start(client, w.other_teacher, lecture["id"])).status_code == 404
    assert (await start(client, w.admin, lecture["id"])).status_code == 201


async def test_one_open_recording_per_lecture(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture, ticket = await recording(client, w)

    again = await start(client, w.teacher, lecture["id"])
    assert again.status_code == 409
    assert again.json()["type"].endswith("recording-in-progress")

    sid = ticket["session"]["id"]
    stopped = await client.post(f"/api/v1/recording-sessions/{sid}/stop", headers=w.teacher.headers)
    assert stopped.status_code == 200
    assert (await start(client, w.teacher, lecture["id"])).status_code == 201


async def test_concurrent_first_starts_return_one_recording(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture = await create_lecture(client, w.teacher, w.course_id, days=0)

    responses = await asyncio.gather(*(start(client, w.teacher, lecture["id"]) for _ in range(4)))

    assert sorted(response.status_code for response in responses) == [201, 409, 409, 409]
    assert len(await audit(db, "recording.started")) == 1


async def test_pause_resume_stop_are_audited(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    _lecture, ticket = await recording(client, w)
    base = f"/api/v1/recording-sessions/{ticket['session']['id']}"
    h = w.teacher.headers

    paused = await client.post(f"{base}/pause", headers=h)
    paused_again = await client.post(f"{base}/pause", headers=h)
    resumed = await client.post(f"{base}/resume", headers=h)
    stopped = await client.post(f"{base}/stop", headers=h)
    late = await client.post(f"{base}/resume", headers=h)
    renew = await client.post(f"{base}/ticket", headers=h)

    assert paused.json()["status"] == "paused"
    assert paused_again.status_code == 200
    assert resumed.json()["status"] == "live"
    assert stopped.json()["status"] == "ended"
    assert stopped.json()["ended_at"] is not None
    assert late.status_code == 409
    assert late.json()["type"].endswith("recording-ended")
    assert renew.status_code == 409
    assert len(await audit(db, "recording.paused")) == 1  # the no-op pause wrote nothing
    assert len(await audit(db, "recording.resumed")) == 1
    (entry,) = await audit(db, "recording.stopped")
    assert entry.before == {"session_id": ticket["session"]["id"], "status": "live"}


@pytest.mark.parametrize("control", ["pause", "resume", "ticket"])
async def test_controls_wait_for_a_concurrent_stop(
    client: httpx.AsyncClient,
    db: AsyncSession,
    app: FastAPI,
    make_user: MakeUser,
    control: str,
) -> None:
    w = await World.build(client, make_user)
    _lecture, ticket = await recording(client, w)
    session_id = uuid.UUID(ticket["session"]["id"])
    base = f"/api/v1/recording-sessions/{session_id}"
    if control == "resume":
        assert (await client.post(f"{base}/pause", headers=w.teacher.headers)).status_code == 200

    async with app.state.sessionmaker() as stopping:
        row = await stopping.scalar(
            select(RecordingSession).where(RecordingSession.id == session_id).with_for_update()
        )
        assert row is not None
        row.status = "ended"
        await stopping.flush()
        pending = asyncio.create_task(client.post(f"{base}/{control}", headers=w.teacher.headers))
        try:
            # Wait for the competing request to actually reach the row lock before
            # committing the stop. This reproduces a stale pre-stop ORM snapshot.
            async with asyncio.timeout(5):
                while True:
                    waiting = await db.scalar(
                        text(
                            "select exists(select 1 from pg_stat_activity "
                            "where datname = current_database() and wait_event_type = 'Lock' "
                            "and query ilike '%recording_sessions%')"
                        )
                    )
                    await db.commit()  # refresh Postgres activity statistics on the next poll
                    if waiting:
                        break
                    await asyncio.sleep(0.01)
            await stopping.commit()
            response = await pending
        finally:
            await stopping.rollback()
            if not pending.done():
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)

    assert response.status_code == 409
    assert response.json()["type"].endswith("recording-ended")
    row = await db.get(RecordingSession, session_id, populate_existing=True)
    assert row is not None
    assert row.status == "ended"


async def test_students_cannot_control_a_recording(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    _lecture, ticket = await recording(client, w)
    base = f"/api/v1/recording-sessions/{ticket['session']['id']}"

    assert (await client.post(f"{base}/stop", headers=w.student.headers)).status_code == 403
    assert (await client.post(f"{base}/stop", headers=w.outsider.headers)).status_code == 404
    missing = f"/api/v1/recording-sessions/{uuid.uuid4()}/stop"
    assert (await client.post(missing, headers=w.teacher.headers)).status_code == 404


async def test_tickets_work_once_and_expire(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    _lecture, first = await recording(client, w)
    sid = uuid.UUID(first["session"]["id"])

    renewed = await client.post(
        f"/api/v1/recording-sessions/{sid}/ticket", headers=w.teacher.headers
    )
    second = renewed.json()["ticket"]
    (entry,) = await audit(db, "recording.ticket_renewed")
    assert entry.actor_id == w.teacher.id
    assert entry.target_id == first["session"]["lecture_id"]
    assert entry.after == {"session_id": str(sid)}  # no ticket material in the audit

    assert await redeem_ticket(db, sid, first["ticket"]) is None  # replaced by the renewal
    assert await redeem_ticket(db, uuid.uuid4(), second) is None  # wrong session
    assert await redeem_ticket(db, sid, second) is not None
    assert await redeem_ticket(db, sid, second) is None  # spent

    third = (
        await client.post(f"/api/v1/recording-sessions/{sid}/ticket", headers=w.teacher.headers)
    ).json()["ticket"]
    row = await db.get(RecordingSession, sid, populate_existing=True)
    assert row is not None
    row.ticket_expires_at = now_utc() - timedelta(seconds=1)
    await db.commit()
    assert await redeem_ticket(db, sid, third) is None
    assert len(await audit(db, "recording.ticket_renewed")) == 2


async def test_archived_lectures_cannot_be_recorded(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture = await create_lecture(client, w.teacher, w.course_id, days=0)
    archived = await client.patch(
        f"/api/v1/lectures/{lecture['id']}", json={"status": "archived"}, headers=w.teacher.headers
    )
    assert archived.status_code == 200

    refused = await start(client, w.teacher, lecture["id"])
    assert refused.status_code == 409
    assert refused.json()["type"].endswith("lecture-archived")


async def test_course_members_read_the_live_state(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture, ticket = await recording(client, w)
    transcript = await live_transcript(db, uuid.UUID(lecture["id"]))
    for seq in range(3):
        db.add(
            TranscriptSegment(
                transcript_id=transcript.id,
                seq=seq,
                recording_session_id=uuid.UUID(ticket["session"]["id"]),
                start_ms=seq * 1000,
                end_ms=seq * 1000 + 900,
                text=f"Phrase {seq}",
            )
        )
    await db.commit()
    url = f"/api/v1/lectures/{lecture['id']}/live/state"

    snapshot = await client.get(url, headers=w.student.headers)
    after = await client.get(f"{url}?after_seq=0", headers=w.student.headers)

    assert snapshot.status_code == 200
    assert snapshot.json()["session"]["status"] == "live"
    assert [s["text"] for s in snapshot.json()["segments"]] == ["Phrase 0", "Phrase 1", "Phrase 2"]
    assert [s["seq"] for s in after.json()["segments"]] == [1, 2]
    assert (await client.get(url, headers=w.outsider.headers)).status_code == 404


async def test_live_state_before_any_recording(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture = await create_lecture(client, w.teacher, w.course_id, days=0)

    state = await client.get(
        f"/api/v1/lectures/{lecture['id']}/live/state", headers=w.student.headers
    )

    assert state.json() == {"session": None, "segments": [], "translations": []}
