"""Group transcript lines into whole sentences for translation (ADR 0025).

Recognisers cut lines at pauses, not at sentence ends. Translating half a sentence
gives poor results, so lines are grouped: a sentence closes at final punctuation, when
it spans `max_ms`, at the end of a recording session, or where an already stored
translation unit ends (so a boundary, once used, never moves).
"""

import re
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Protocol

# . ! ? … and the CJK and Arabic full stops, question and exclamation marks,
# optionally followed by closing quotes or brackets.
SENTENCE_END = re.compile(r"[.!?…。！？؟][\s'\"»”’)\]]*$")  # noqa: RUF001


class Line(Protocol):
    @property
    def seq(self) -> int: ...
    @property
    def start_ms(self) -> int: ...
    @property
    def end_ms(self) -> int: ...
    @property
    def text(self) -> str: ...
    @property
    def recording_session_id(self) -> uuid.UUID | None: ...


@dataclass(frozen=True)
class Sentence:
    seq_from: int
    seq_to: int
    text: str


def assemble(
    lines: Sequence[Line],
    *,
    max_ms: int,
    complete: bool,
    forced_ends: Collection[int] = (),
) -> list[Sentence]:
    """Sentences of `lines` (ordered by seq). The last, unfinished sentence is only
    returned when `complete` (the recording has stopped, or the transcript is final)."""
    sentences: list[Sentence] = []
    current: list[Line] = []

    def close() -> None:
        if current:
            text = " ".join(line.text.strip() for line in current if line.text.strip())
            if text:
                sentences.append(Sentence(current[0].seq, current[-1].seq, text))
            current.clear()

    for index, line in enumerate(lines):
        if current and line.recording_session_id != current[-1].recording_session_id:
            close()
        current.append(line)
        last = index == len(lines) - 1
        if (
            line.seq in forced_ends
            or SENTENCE_END.search(line.text.strip())
            or line.end_ms - current[0].start_ms >= max_ms
            or (not last and lines[index + 1].recording_session_id != line.recording_session_id)
        ):
            close()
    if complete:
        close()
    return sentences
