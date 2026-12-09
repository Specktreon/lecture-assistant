"""Batch speech recognition interface (blueprint rule 7, ADR 0022).

After a recording ends, its whole audio is transcribed again, more carefully than the
live pass, with word timings. Implementations: `ReplayBatchASR` (tests, local dev) and
`WhisperBatchASR` (free, local GPU or CPU).
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class BatchWord:
    text: str
    start_ms: int
    end_ms: int
    probability: float | None = None


@dataclass(frozen=True)
class BatchSegment:
    """One sentence-like unit; times are milliseconds from the start of the recording."""

    start_ms: int
    end_ms: int
    text: str
    confidence: float | None = None
    words: list[BatchWord] = field(default_factory=list)


class BatchASR(Protocol):
    name: str

    @property
    def model(self) -> str:
        """Model identifier stored on the transcript version."""
        ...

    async def transcribe(
        self, audio: Path, *, language: str, duration_ms: int, prompt: str | None = None
    ) -> list[BatchSegment]:
        """Transcribe a 16 kHz mono PCM16 WAV file. `prompt` lists words the speaker
        is likely to use (from the lecture's slides), to spell them right."""
        ...
