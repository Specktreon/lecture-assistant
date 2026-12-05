"""Where archived audio lives (ADR 0017). Local folder now; object storage later."""

import asyncio
import struct
from pathlib import Path
from typing import Protocol

from lecture_assistant.ai.asr import SAMPLE_RATE


class AudioStore(Protocol):
    async def put(self, path: str, data: bytes) -> None: ...

    async def get(self, path: str) -> bytes: ...


class LocalAudioStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _file(self, path: str) -> Path:
        target = (self.root / path).resolve()
        if not target.is_relative_to(self.root.resolve()):
            raise ValueError("path escapes the audio store")
        return target

    async def put(self, path: str, data: bytes) -> None:
        def write() -> None:
            target = self._file(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(target.suffix + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(target)  # atomic: readers never see half a file

        await asyncio.to_thread(write)

    async def get(self, path: str) -> bytes:
        return await asyncio.to_thread(self._file(path).read_bytes)


def wav_bytes(pcm: bytes, sample_rate: int = SAMPLE_RATE) -> bytes:
    """PCM16 mono wrapped in a WAV header."""
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(pcm),
        b"WAVE",
        b"fmt ",
        16,
        1,  # PCM
        1,  # mono
        sample_rate,
        sample_rate * 2,
        2,
        16,
        b"data",
        len(pcm),
    )
    return header + pcm
