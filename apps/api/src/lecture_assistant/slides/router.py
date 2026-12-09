"""Lecture slides: teachers upload one PDF; students download it with the materials.

The PDF is sent as the raw request body (`application/pdf`), so no multipart parser is
needed. Its text feeds transcription and study-material generation (ADR 0030).
"""

import asyncio
import hashlib
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import FileResponse

from lecture_assistant.audit.service import record_audit
from lecture_assistant.core.deps import DbSession, SettingsDep
from lecture_assistant.core.errors import AppError, NotFoundError
from lecture_assistant.lectures.service import LectureScope, lecture_scope
from lecture_assistant.live.storage import LocalAudioStore
from lecture_assistant.policy import Action
from lecture_assistant.slides.models import LectureSlides
from lecture_assistant.slides.schemas import SlidesOut
from lecture_assistant.slides.service import InvalidSlidesError, read_pages, slides_for
from lecture_assistant.uploads.body import read_limited

router = APIRouter(prefix="/api/v1", tags=["slides"])

MAX_SLIDES_BYTES = 50 * 1024 * 1024


class InvalidSlidesUploadError(AppError):
    status = 422
    code = "invalid-slides"
    title = "This file is not a readable PDF"


def _out(slides: LectureSlides) -> SlidesOut:
    return SlidesOut(
        page_count=slides.page_count,
        pages_with_text=sum(1 for page in slides.pages if page),
        size_bytes=slides.size_bytes,
        uploaded_at=slides.created_at,
    )


@router.put(
    "/lectures/{lecture_id}/slides",
    operation_id="uploadSlides",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def upload_slides(
    request: Request,
    db: DbSession,
    settings: SettingsDep,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.SLIDES_MANAGE))],
) -> SlidesOut:
    """Add or replace the lecture's slides (PDF, up to 50 MB)."""
    scope.course.require_writable()
    data = await read_limited(request, MAX_SLIDES_BYTES)
    try:
        pages = await asyncio.to_thread(read_pages, data)
    except InvalidSlidesError as exc:
        raise InvalidSlidesUploadError() from exc
    lecture = scope.lecture
    store = LocalAudioStore(settings.audio_store_dir)
    path = f"{lecture.id}/slides/{uuid.uuid4()}.pdf"
    await store.put(path, data)
    old = await slides_for(db, lecture.id)
    if old is not None:
        await db.delete(old)
        await db.flush()
    slides = LectureSlides(
        lecture_id=lecture.id,
        storage_path=path,
        size_bytes=len(data),
        checksum=hashlib.sha256(data).hexdigest(),
        page_count=len(pages),
        pages=pages,
        uploaded_by=scope.course.principal.id,
    )
    db.add(slides)
    await db.flush()
    record_audit(
        db,
        actor_id=scope.course.principal.id,
        action="slides.uploaded",
        target_type="lecture",
        target_id=lecture.id,
        after={"pages": len(pages), "replaced": old is not None},
    )
    await db.commit()
    await db.refresh(slides)
    if old is not None:
        await store.remove_file(old.storage_path)
    return _out(slides)


async def _readable(db: DbSession, scope: LectureScope) -> LectureSlides:
    slides = await slides_for(db, scope.lecture.id)
    # Students see the slides with the study materials, once those are published.
    if slides is None or (not scope.manage and scope.lecture.materials_published_at is None):
        raise NotFoundError()
    return slides


@router.get("/lectures/{lecture_id}/slides", operation_id="getSlides")
async def get_slides(
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.SLIDES_READ))],
) -> SlidesOut:
    return _out(await _readable(db, scope))


@router.get(
    "/lectures/{lecture_id}/slides/file",
    operation_id="downloadSlides",
    response_class=FileResponse,
    responses={200: {"content": {"application/pdf": {}}}},
)
async def download_slides(
    db: DbSession,
    settings: SettingsDep,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.SLIDES_READ))],
) -> FileResponse:
    slides = await _readable(db, scope)
    path = LocalAudioStore(settings.audio_store_dir).local_path(slides.storage_path)
    if not path.is_file():
        raise NotFoundError()
    return FileResponse(
        path,
        media_type="application/pdf",
        filename="slides.pdf",
        headers={"Cache-Control": "private, no-store"},
    )


@router.delete(
    "/lectures/{lecture_id}/slides",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteSlides",
)
async def delete_slides(
    db: DbSession,
    settings: SettingsDep,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.SLIDES_MANAGE))],
) -> None:
    scope.course.require_writable()
    slides = await slides_for(db, scope.lecture.id)
    if slides is None:
        return
    path = slides.storage_path
    await db.delete(slides)
    record_audit(
        db,
        actor_id=scope.course.principal.id,
        action="slides.deleted",
        target_type="lecture",
        target_id=scope.lecture.id,
    )
    await db.commit()
    await LocalAudioStore(settings.audio_store_dir).remove_file(path)
