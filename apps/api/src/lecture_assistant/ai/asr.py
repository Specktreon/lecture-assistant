"""Streaming speech recognition interface (blueprint rule 7).

Audio is PCM16 mono at 16 kHz in 100 ms frames (3200 bytes). Times are milliseconds from
the start of the recording session. Implementations: `ReplayASR` (tests, local dev) and
`WhisperStreamingASR` (free, runs on the local GPU; ADR 0018).
"""

from dataclasses import dataclass
from typing import Protocol

SAMPLE_RATE = 16_000
FRAME_MS = 100
FRAME_BYTES = SAMPLE_RATE * 2 * FRAME_MS // 1000  # 3200


@dataclass(frozen=True)
class AsrEvent:
    """Partial text replaces the previous partial; final text is one finished sentence."""

    final: bool
    text: str
    start_ms: int
    end_ms: int
    confidence: float | None = None


class AsrStream(Protocol):
    async def feed(self, pcm: bytes) -> list[AsrEvent]:
        """Add contiguous audio (whole frames) and return the events it produced."""
        ...

    async def flush(self) -> list[AsrEvent]:
        """Finish the sentence in progress (pause or stop)."""
        ...

    async def aclose(self) -> None: ...


class StreamingASR(Protocol):
    name: str

    def open(self, *, language: str, offset_ms: int) -> AsrStream:
        """Start recognising audio whose first frame sits at `offset_ms`."""
        ...
