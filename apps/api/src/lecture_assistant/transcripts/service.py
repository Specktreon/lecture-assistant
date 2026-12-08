"""Transcript versions: the current one, teacher corrections, signed audio links.

Live and final versions are never changed. The first correction copies the current
version into a `corrected` one, which is the teacher's working copy from then on
(ADR 0021).
"""

import base64
import hashlib
import hmac
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, insert, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.lectures.models import Lecture
from lecture_assistant.transcripts.models import Transcript, TranscriptKind, TranscriptSegment
from lecture_assistant.transcripts.translation import copy_units

AUDIO_PATH = "/api/v1/audio/"


async def current_transcript(db: AsyncSession, lecture_id: uuid.UUID) -> Transcript | None:
    return await db.scalar(
        select(Transcript).where(Transcript.lecture_id == lecture_id, Transcript.is_current)
    )


async def lock_lecture(db: AsyncSession, lecture_id: uuid.UUID) -> None:
    """Serialize version changes of one lecture (same lock as transcript creation)."""
    await db.execute(select(Lecture.id).where(Lecture.id == lecture_id).with_for_update())


async def working_copy(db: AsyncSession, current: Transcript) -> Transcript:
    """The corrected version to edit: the current one, or a new copy of it."""
    if current.kind == TranscriptKind.CORRECTED.value:
        return current
    version = await db.scalar(
        select(func.coalesce(func.max(Transcript.version), 0) + 1).where(
            Transcript.lecture_id == current.lecture_id,
            Transcript.kind == TranscriptKind.CORRECTED.value,
        )
    )
    copy = Transcript(
        lecture_id=current.lecture_id,
        kind=TranscriptKind.CORRECTED.value,
        version=int(version or 1),
        based_on_id=current.id,
        model=current.model,
        is_current=False,
    )
    db.add(copy)
    current.is_current = False
    await db.flush()
    copy.is_current = True
    columns = (
        "seq",
        "recording_session_id",
        "start_ms",
        "end_ms",
        "text",
        "confidence",
        "speaker",
        "words",
    )
    source = select(
        literal(copy.id, TranscriptSegment.transcript_id.type).label("transcript_id"),
        *(getattr(TranscriptSegment, name) for name in columns),
    ).where(TranscriptSegment.transcript_id == current.id)
    await db.execute(insert(TranscriptSegment).from_select(["transcript_id", *columns], source))
    await copy_units(db, current.id, copy.id)
    await db.flush()
    return copy


# --- Signed audio links ----------------------------------------------------------------


def _signature(secret: str, recording_id: uuid.UUID, expires: int) -> str:
    mac = hmac.new(secret.encode(), f"audio:{recording_id}:{expires}".encode(), hashlib.sha256)
    return base64.urlsafe_b64encode(mac.digest()[:18]).decode().rstrip("=")


def sign_audio(
    secret: str, recording_id: uuid.UUID, seconds: int, now: datetime | None = None
) -> tuple[str, datetime]:
    """A path that plays the recording until it expires: (path, expires_at)."""
    expires_at = (now or datetime.now(UTC)) + timedelta(seconds=seconds)
    expires = int(expires_at.timestamp())
    token = f"{recording_id.hex}.{expires}.{_signature(secret, recording_id, expires)}"
    return AUDIO_PATH + token, datetime.fromtimestamp(expires, UTC)


def verify_audio(secret: str, token: str, now: datetime | None = None) -> uuid.UUID | None:
    """The recording id of a valid, unexpired token; None otherwise."""
    parts = token.split(".")
    if len(parts) != 3:
        return None
    raw_id, raw_expires, signature = parts
    try:
        recording_id = uuid.UUID(hex=raw_id)
        expires = int(raw_expires)
    except ValueError:
        return None
    expected = _signature(secret, recording_id, expires)
    if not hmac.compare_digest(expected, signature):
        return None
    if expires < (now or datetime.now(UTC)).timestamp():
        return None
    return recording_id
