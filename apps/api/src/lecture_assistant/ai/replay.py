"""`ReplayASR`: deterministic recognition from a script, for tests and local development.

The script lists sentences with their times in the recording. As audio is fed, the
stream emits a growing partial for the sentence being "spoken" and a final once the
audio passes its end. Without a script it narrates numbered demo sentences every 4 s.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

from lecture_assistant.ai.asr import FRAME_BYTES, FRAME_MS, AsrEvent
from lecture_assistant.ai.batch import BatchSegment, BatchWord

PARTIAL_EVERY_MS = 500
DEMO_SENTENCE_MS = 4_000


@dataclass(frozen=True)
class ScriptLine:
    start_ms: int
    end_ms: int
    text: str


def load_script(path: Path) -> list[ScriptLine]:
    """JSON list of {"start_ms", "end_ms", "text"}."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [ScriptLine(int(r["start_ms"]), int(r["end_ms"]), str(r["text"])) for r in raw]


def demo_line(index: int) -> ScriptLine:
    start = index * DEMO_SENTENCE_MS
    return ScriptLine(
        start, start + DEMO_SENTENCE_MS - 200, f"Phrase de démonstration {index + 1}."
    )


@dataclass
class ReplayStream:
    script: list[ScriptLine] | None
    position_ms: int
    # Sentences that ended before this point were recognised before a resume.
    offset_floor_ms: int
    _done: set[int] = field(default_factory=set)
    _last_partial_ms: int = -PARTIAL_EVERY_MS
    closed: bool = False

    def _lines_until(self, ms: int) -> list[tuple[int, ScriptLine]]:
        if self.script is not None:
            return list(enumerate(self.script))
        last = ms // DEMO_SENTENCE_MS
        return [(i, demo_line(i)) for i in range(last + 1)]

    async def feed(self, pcm: bytes) -> list[AsrEvent]:
        if self.closed:
            raise RuntimeError("stream closed")
        self.position_ms += len(pcm) // FRAME_BYTES * FRAME_MS
        events: list[AsrEvent] = []
        current: ScriptLine | None = None
        for index, line in self._lines_until(self.position_ms):
            if index in self._done or line.end_ms <= self.offset_floor_ms:
                continue
            if line.end_ms <= self.position_ms:
                self._done.add(index)
                events.append(AsrEvent(True, line.text, line.start_ms, line.end_ms, 0.95))
            elif line.start_ms <= self.position_ms:
                current = line
        if current and self.position_ms - self._last_partial_ms >= PARTIAL_EVERY_MS:
            self._last_partial_ms = self.position_ms
            events.append(
                AsrEvent(
                    False, _spoken(current, self.position_ms), current.start_ms, self.position_ms
                )
            )
        return events

    async def flush(self) -> list[AsrEvent]:
        events = []
        for index, line in self._lines_until(self.position_ms):
            if index in self._done or line.end_ms <= self.offset_floor_ms:
                continue
            if line.start_ms < self.position_ms:
                self._done.add(index)
                text = _spoken(line, self.position_ms)
                events.append(AsrEvent(True, text, line.start_ms, self.position_ms, 0.9))
        return events

    async def aclose(self) -> None:
        self.closed = True


def _spoken(line: ScriptLine, position_ms: int) -> str:
    """The words 'said' so far, in proportion to elapsed time."""
    words = line.text.split()
    share = (position_ms - line.start_ms) / max(1, line.end_ms - line.start_ms)
    count = max(1, min(len(words), round(len(words) * share)))
    return " ".join(words[:count])


class ReplayASR:
    name = "replay"

    def __init__(self, script: list[ScriptLine] | None = None) -> None:
        self.script = script
        self.opened: list[ReplayStream] = []

    def open(self, *, language: str, offset_ms: int) -> ReplayStream:
        del language
        stream = ReplayStream(self.script, offset_ms, offset_ms)
        self.opened.append(stream)
        return stream


def _words(line: ScriptLine, end_ms: int) -> list[BatchWord]:
    """Spread the words of a line evenly over its time."""
    words = line.text.split()
    span = max(1, end_ms - line.start_ms) / max(1, len(words))
    return [
        BatchWord(
            word, line.start_ms + round(i * span), line.start_ms + round((i + 1) * span), 0.97
        )
        for i, word in enumerate(words)
    ]


class ReplayBatchASR:
    """The script's sentences that fall inside the recording, with even word timings."""

    name = "replay"

    def __init__(self, script: list[ScriptLine] | None = None) -> None:
        self.script = script
        self.calls: list[tuple[Path, str, int]] = []
        self.prompts: list[str | None] = []

    @property
    def model(self) -> str:
        return "replay-batch"

    async def transcribe(
        self, audio: Path, *, language: str, duration_ms: int, prompt: str | None = None
    ) -> list[BatchSegment]:
        self.calls.append((audio, language, duration_ms))
        self.prompts.append(prompt)
        if self.script is not None:
            lines = self.script
        else:
            lines = [demo_line(i) for i in range(duration_ms // DEMO_SENTENCE_MS + 1)]
        segments = []
        for line in lines:
            if line.start_ms >= duration_ms:
                continue
            end = min(line.end_ms, duration_ms)
            text = line.text if end == line.end_ms else _spoken(line, end)
            segments.append(
                BatchSegment(
                    line.start_ms,
                    end,
                    text,
                    0.97,
                    _words(ScriptLine(line.start_ms, end, text), end),
                )
            )
        return segments
