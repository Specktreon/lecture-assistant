"""Runs real Whisper (downloads a model). Only with RUN_WHISPER_TESTS=1 and the local extra."""

import os
from pathlib import Path

import pytest

from asr_bakeoff.audio import load_audio

pytestmark = [
    pytest.mark.whisper,
    pytest.mark.skipif(
        os.environ.get("RUN_WHISPER_TESTS") != "1",
        reason="set RUN_WHISPER_TESTS=1 to run real Whisper",
    ),
]


def test_glossary_prompt() -> None:
    pytest.importorskip("faster_whisper")
    from asr_bakeoff.providers.whisper_local import glossary_prompt

    assert glossary_prompt(["backpropagation", "ReLU"]) == "Glossary: Backpropagation, ReLU."
    assert glossary_prompt([]) is None


def test_transcribes_tone_without_crashing(tone_wav: Path) -> None:
    pytest.importorskip("faster_whisper")
    from asr_bakeoff.providers.whisper_local import WhisperLocalProvider

    transcript = WhisperLocalProvider(model="tiny").transcribe(
        load_audio(tone_wav), terms=[], language="en"
    )

    assert transcript.provider == "whisper-local"
