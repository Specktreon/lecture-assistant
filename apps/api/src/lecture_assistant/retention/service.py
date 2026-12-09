"""Retention rules (ADR 0029).

- Lecture audio (the master WAV and its chunks) is deleted `audio_days` after the
  transcript was published, or after the recording ended if it never was. Teachers
  can delete it earlier. Audio still needed by a pending transcription job is kept.
- Raw analytics events and app sessions are deleted after `events_months`. Rollups
  hold no personal data and are kept.

The periods live in `system_settings` under the key "retention"; admins change them.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from fastapi import Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lecture_assistant.analytics.models import AnalyticsEvent, UserSession
from lecture_assistant.audit.service import record_audit
from lecture_assistant.core.config import Settings
from lecture_assistant.core.models import SystemSetting
from lecture_assistant.lectures.models import Lecture
from lecture_assistant.live.models import Recording, RecordingSession
from lecture_assistant.live.storage import AudioStore

logger = logging.getLogger(__name__)

SETTING_KEY = "retention"


class RetentionPolicy(BaseModel):
    """How long personal data is kept. 0 audio days deletes audio as soon as the
    transcript is published (or the recording has ended)."""

    audio_days: int = Field(default=90, ge=0, le=3650)
    events_months: int = Field(default=13, ge=1, le=120)


async def load_policy(db: AsyncSession) -> RetentionPolicy:
    value = await db.scalar(select(SystemSetting.value).where(SystemSetting.key == SETTING_KEY))
    if not isinstance(value, dict):
        return RetentionPolicy()
    return RetentionPolicy.model_validate({**RetentionPolicy().model_dump(), **value})


async def save_policy(
    db: AsyncSession,
    policy: RetentionPolicy,
    *,
    actor_id: uuid.UUID,
    request: Request,
    settings: Settings,
) -> None:
    """Store the policy and audit the change in the same transaction."""
    row = await db.get(SystemSetting, SETTING_KEY, with_for_update=True)
    before = (await load_policy(db)).model_dump()
    after = policy.model_dump()
    if row is None:
        db.add(SystemSetting(key=SETTING_KEY, value=after, updated_by=actor_id))
    else:
        row.value = after
        row.updated_by = actor_id
    if before != after:
        record_audit(
            db,
            actor_id=actor_id,
            action="retention.updated",
            target_type="setting",
            target_id=SETTING_KEY,
            before=before,
            after=after,
            request=request,
            settings=settings,
        )
    await db.commit()


def audio_due_at(
    recording: Recording,
    session: RecordingSession,
    lecture: Lecture,
    policy: RetentionPolicy,
) -> datetime:
    """When retention deletes this recording's audio."""
    if recording.retention_until is not None:
        return recording.retention_until
    start = lecture.transcript_published_at or session.ended_at or recording.created_at
    return start + timedelta(days=policy.audio_days)


# Audio past its date, unless a transcription job of the lecture still needs it.
DUE_AUDIO = text(
    """
    select r.id
    from recordings r
    join recording_sessions s on s.id = r.recording_session_id
    join lectures l on l.id = r.lecture_id
    where r.deleted_at is null
      and coalesce(
            r.retention_until,
            coalesce(l.transcript_published_at, s.ended_at, r.created_at)
              + make_interval(days => cast(:days as integer))
          ) <= :now
      and not exists (
            select 1 from processing_jobs j
            where j.lecture_id = l.id and j.status in ('pending', 'running')
          )
    order by r.created_at
    limit 500
    """
)


async def delete_audio(
    db: AsyncSession,
    store: AudioStore,
    recording: Recording,
    *,
    now: datetime,
    actor_id: uuid.UUID | None,
    reason: str,
) -> None:
    """Remove a recording's files (master and chunks), then mark it deleted and audit
    it. The caller commits. If the commit fails, the files are already gone: the
    playback endpoint then answers 404 and the next run marks the row."""
    await store.remove_tree(f"{recording.lecture_id}/{recording.recording_session_id}")
    recording.deleted_at = now
    record_audit(
        db,
        actor_id=actor_id,
        action="recording.audio_deleted",
        target_type="lecture",
        target_id=recording.lecture_id,
        after={"recording_id": str(recording.id), "reason": reason},
    )


@dataclass(frozen=True)
class RetentionResult:
    recordings: int
    events: int
    sessions: int

    def as_log(self) -> dict[str, Any]:
        return {"recordings": self.recordings, "events": self.events, "sessions": self.sessions}


def months_before(moment: datetime, months: int) -> datetime:
    """The same day-of-month `months` earlier (clamped to the month's last day)."""
    month_index = moment.year * 12 + moment.month - 1 - months
    year, month = divmod(month_index, 12)
    month += 1
    for day in (moment.day, 30, 29, 28):
        try:
            return moment.replace(year=year, month=month, day=day)
        except ValueError:
            continue
    raise ValueError("unreachable")  # pragma: no cover


async def apply_retention(
    sessionmaker: async_sessionmaker[AsyncSession], store: AudioStore, now: datetime
) -> RetentionResult:
    """Delete what is past its retention period. Idempotent; safe to run any time."""
    async with sessionmaker() as db:
        policy = await load_policy(db)
        ids = list(await db.scalars(DUE_AUDIO, {"days": policy.audio_days, "now": now}))
    deleted = 0
    for recording_id in ids:
        async with sessionmaker() as db:
            recording = await db.get(Recording, recording_id, with_for_update=True)
            if recording is None or recording.deleted_at is not None:
                continue
            await delete_audio(db, store, recording, now=now, actor_id=None, reason="retention")
            await db.commit()
            deleted += 1
    cutoff = months_before(now, policy.events_months)
    async with sessionmaker() as db:
        events = await db.execute(delete(AnalyticsEvent).where(AnalyticsEvent.occurred_at < cutoff))
        sessions = await db.execute(
            delete(UserSession).where(
                func.coalesce(UserSession.ended_at, UserSession.last_seen_at) < cutoff
            )
        )
        await db.commit()
    result = RetentionResult(
        recordings=deleted,
        events=events.rowcount or 0,  # type: ignore[attr-defined]
        sessions=sessions.rowcount or 0,  # type: ignore[attr-defined]
    )
    logger.info("retention.applied", extra=result.as_log())
    return result
