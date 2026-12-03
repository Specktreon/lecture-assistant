"""Provider interfaces shared by every ASR adapter."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from asr_bakeoff.audio import Audio


@dataclass(frozen=True)
class Word:
    start_s: float
    end_s: float
    text: str


@dataclass(frozen=True)
class Segment:
    start_s: float
    end_s: float
    text: str
    words: tuple[Word, ...] = ()


@dataclass
class Transcript:
    provider: str
    model: str
    language: str | None
    segments: list[Segment] = field(default_factory=list)
    processing_s: float = 0.0

    @property
    def text(self) -> str:
        return " ".join(s.text.strip() for s in self.segments if s.text.strip())


@dataclass(frozen=True)
class StreamEvent:
    """A final segment from a streaming provider.

    `audio_end_s` is where the segment ends in the audio; `received_at_s` is when it
    arrived, on the same clock as audio playback (0 = first audio byte sent).
    """

    text: str
    audio_end_s: float
    received_at_s: float

    @property
    def latency_s(self) -> float:
        return self.received_at_s - self.audio_end_s


@runtime_checkable
class BatchProvider(Protocol):
    name: str

    def transcribe(self, audio: Audio, *, terms: list[str], language: str | None) -> Transcript: ...


@runtime_checkable
class StreamingProvider(Protocol):
    name: str

    def stream(
        self,
        chunks: AsyncIterator[bytes],
        *,
        chunk_ms: int,
        terms: list[str],
        language: str | None,
    ) -> AsyncIterator[StreamEvent]: ...
