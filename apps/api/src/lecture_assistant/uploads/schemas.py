import uuid
from typing import Literal

from pydantic import BaseModel, Field

# 30 s of 16 kHz mono PCM16, the same pieces the live recorder archives.
CHUNK_SECONDS = 30
MAX_HOURS = 4
MAX_CHUNKS = MAX_HOURS * 3600 // CHUNK_SECONDS


class StartUploadRequest(BaseModel):
    # The teacher confirms everyone recorded was told, as for a live recording.
    consent_confirmed: Literal[True]


class UploadOut(BaseModel):
    session_id: uuid.UUID
    chunk_seconds: int = CHUNK_SECONDS
    max_chunks: int = MAX_CHUNKS
    # Pieces already stored, so an interrupted upload resumes where it stopped.
    received: list[int] = Field(default_factory=list)


class CompleteUploadRequest(BaseModel):
    chunks: int = Field(ge=1, le=MAX_CHUNKS)
