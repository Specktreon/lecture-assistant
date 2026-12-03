import wave
from pathlib import Path

import numpy as np
import pytest


def write_tone(path: Path, seconds: float, rate: int = 44_100) -> Path:
    t = np.arange(int(seconds * rate)) / rate
    samples = (0.3 * np.sin(2 * np.pi * 440 * t) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.tobytes())
    return path


@pytest.fixture
def tone_wav(tmp_path: Path) -> Path:
    return write_tone(tmp_path / "tone.wav", 3.0)


@pytest.fixture
def lectures_dir(tmp_path: Path) -> Path:
    root = tmp_path / "data"
    lecture = root / "lecture-1"
    lecture.mkdir(parents=True)
    write_tone(lecture / "audio.wav", 2.0)
    (lecture / "reference.txt").write_text(
        "Backpropagation computes gradients. The learning rate matters.", "utf-8"
    )
    (lecture / "terms.txt").write_text("# glossary\nbackpropagation\nlearning rate\n", "utf-8")
    (root / "incomplete").mkdir()  # no audio: must be skipped
    return root
