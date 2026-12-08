"""Grouping recognised lines into sentences for translation (ADR 0025)."""

import uuid
from dataclasses import dataclass

from lecture_assistant.transcripts.sentences import Sentence, assemble

A = uuid.uuid4()
B = uuid.uuid4()


@dataclass(frozen=True)
class L:
    seq: int
    text: str
    start_ms: int = 0
    end_ms: int = 0
    recording_session_id: uuid.UUID | None = A


def lines(*texts: str, step: int = 1000) -> list[L]:
    return [L(i, t, i * step, i * step + step - 100) for i, t in enumerate(texts)]


def test_lines_join_until_final_punctuation() -> None:
    result = assemble(
        lines("Bonjour", "à tous.", "Aujourd'hui", "les espaces", "vectoriels ?"),
        max_ms=8000,
        complete=False,
    )
    assert result == [
        Sentence(0, 1, "Bonjour à tous."),
        Sentence(2, 4, "Aujourd'hui les espaces vectoriels ?"),
    ]


def test_an_unfinished_sentence_waits_until_complete() -> None:
    parts = lines("Une phrase.", "qui continue")
    assert assemble(parts, max_ms=8000, complete=False) == [Sentence(0, 0, "Une phrase.")]
    assert assemble(parts, max_ms=8000, complete=True)[-1] == Sentence(1, 1, "qui continue")


def test_long_runs_close_after_max_ms() -> None:
    result = assemble(lines("a", "b", "c", "d", "e", step=3000), max_ms=8000, complete=False)
    assert [(s.seq_from, s.seq_to) for s in result] == [(0, 2)]


def test_other_scripts_and_closing_quotes_end_sentences() -> None:
    result = assemble(
        lines("好。", "هل هذا واضح؟", "Il dit « oui. »", "fin…"), max_ms=60_000, complete=False
    )
    assert [(s.seq_from, s.seq_to) for s in result] == [(0, 0), (1, 1), (2, 2), (3, 3)]


def test_recording_sessions_and_stored_boundaries_split_sentences() -> None:
    parts = [L(0, "avant", 0, 900, A), L(1, "après", 0, 900, B), L(2, "suite", 1000, 1900, B)]
    assert [(s.seq_from, s.seq_to) for s in assemble(parts, max_ms=8000, complete=True)] == [
        (0, 0),
        (1, 2),
    ]
    forced = assemble(parts, max_ms=8000, complete=False, forced_ends={1})
    assert [(s.seq_from, s.seq_to) for s in forced] == [(0, 0), (1, 1)]


def test_blank_lines_never_make_empty_sentences() -> None:
    assert assemble(lines("  ", "."), max_ms=8000, complete=True) == [Sentence(0, 1, ".")]
