"""Decode any audio file (m4a, mp3, wav, ...) to 16 kHz mono PCM16 with PyAV."""

from dataclasses import dataclass
from pathlib import Path

import av
import numpy as np
import numpy.typing as npt

SAMPLE_RATE = 16_000


@dataclass(frozen=True)
class Audio:
    """16 kHz mono signed 16-bit samples."""

    samples: npt.NDArray[np.int16]
    sample_rate: int = SAMPLE_RATE

    @property
    def duration_s(self) -> float:
        return len(self.samples) / self.sample_rate

    def as_float32(self) -> npt.NDArray[np.float32]:
        return (self.samples.astype(np.float32) / 32768.0).astype(np.float32)

    def pcm16_bytes(self) -> bytes:
        return self.samples.astype("<i2").tobytes()

    def chunks(self, chunk_ms: int) -> list[bytes]:
        step = self.sample_rate * chunk_ms // 1000
        raw = self.samples.astype("<i2")
        return [raw[i : i + step].tobytes() for i in range(0, len(raw), step)]

    def trimmed(self, max_seconds: float | None) -> "Audio":
        if max_seconds is None:
            return self
        return Audio(self.samples[: int(max_seconds * self.sample_rate)], self.sample_rate)


def load_audio(path: Path) -> Audio:
    resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
    parts: list[npt.NDArray[np.int16]] = []
    with av.open(str(path)) as container:
        stream = container.streams.audio[0]
        for frame in [*container.decode(stream), None]:
            parts.extend(
                out.to_ndarray().reshape(-1).astype(np.int16) for out in resampler.resample(frame)
            )
    samples = np.concatenate(parts) if parts else np.zeros(0, dtype=np.int16)
    return Audio(samples)
