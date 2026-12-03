from pathlib import Path

from asr_bakeoff.audio import SAMPLE_RATE, load_audio


def test_decodes_and_resamples_to_16k_mono(tone_wav: Path) -> None:
    audio = load_audio(tone_wav)

    assert audio.sample_rate == SAMPLE_RATE
    assert abs(audio.duration_s - 3.0) < 0.05
    assert audio.samples.dtype.name == "int16"


def test_chunks_are_100ms_of_pcm16(tone_wav: Path) -> None:
    chunks = load_audio(tone_wav).chunks(100)

    assert len(chunks[0]) == 1600 * 2
    assert 29 <= len(chunks) <= 31


def test_trim_limits_duration(tone_wav: Path) -> None:
    audio = load_audio(tone_wav).trimmed(1.0)

    assert audio.duration_s == 1.0
