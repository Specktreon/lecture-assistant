"""Deterministic providers for tests and offline runs: they replay a reference text."""

import asyncio
import time
from collections.abc import AsyncIterator

from asr_bakeoff.audio import Audio
from asr_bakeoff.providers.base import Segment, StreamEvent, Transcript

FAKE_TEXT = "this is a fake transcript"


def _split_sentences(text: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    for word in text.split():
        current.append(word)
        if word.endswith((".", "?", "!")):
            parts.append(" ".join(current))
            current = []
    if current:
        parts.append(" ".join(current))
    return parts


class FakeBatchProvider:
    name = "fake"

    def __init__(self, reference: str | None = None) -> None:
        self.reference = reference

    def transcribe(self, audio: Audio, *, terms: list[str], language: str | None) -> Transcript:
        sentences = _split_sentences(self.reference or FAKE_TEXT) or [""]
        step = audio.duration_s / len(sentences)
        segments = [
            Segment(i * step, (i + 1) * step, sentence) for i, sentence in enumerate(sentences)
        ]
        return Transcript(self.name, "fake", language, segments, processing_s=0.0)


class FakeStreamingProvider:
    """Emits one final per sentence `delay_s` after its audio has been sent."""

    name = "fake-stream"

    def __init__(self, reference: str | None = None, delay_s: float = 0.0) -> None:
        self.reference = reference
        self.delay_s = delay_s

    async def stream(
        self,
        chunks: AsyncIterator[bytes],
        *,
        chunk_ms: int,
        terms: list[str],
        language: str | None,
    ) -> AsyncIterator[StreamEvent]:
        received: list[bytes] = [chunk async for chunk in chunks]
        total_s = len(received) * chunk_ms / 1000
        sentences = _split_sentences(self.reference or FAKE_TEXT) or [""]
        step = total_s / len(sentences)
        start = time.perf_counter()
        for i, sentence in enumerate(sentences):
            await asyncio.sleep(0)
            end_s = (i + 1) * step
            yield StreamEvent(
                sentence, end_s, max(end_s, time.perf_counter() - start) + self.delay_s
            )
