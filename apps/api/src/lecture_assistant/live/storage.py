"""Where archived audio lives (ADR 0017). Local folder now; object storage later."""

import asyncio
import hashlib
import shutil
import struct
import tempfile
from pathlib import Path
from typing import Protocol

from lecture_assistant.ai.asr import SAMPLE_RATE


class AudioStore(Protocol):
    async def put(self, path: str, data: bytes) -> None: ...

    async def get(self, path: str) -> bytes: ...

    async def put_file(self, path: str, source: Path) -> None:
        """Store a finished local file under `path` (the source is moved away)."""
        ...

    def local_path(self, path: str) -> Path:
        """A readable local file for `path` (an object store would download it first)."""
        ...

    async def remove_file(self, path: str) -> None:
        """Delete one stored file. No error if it is already gone."""
        ...

    async def remove_tree(self, prefix: str) -> None:
        """Delete everything stored under `prefix` (retention, ADR 0029). No error if
        nothing is there."""
        ...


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

    async def put_file(self, path: str, source: Path) -> None:
        def move() -> None:
            target = self._file(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(target.suffix + ".tmp")
            shutil.move(source, tmp)
            tmp.replace(target)

        await asyncio.to_thread(move)

    def local_path(self, path: str) -> Path:
        return self._file(path)

    async def remove_file(self, path: str) -> None:
        await asyncio.to_thread(self._file(path).unlink, True)

    async def remove_tree(self, prefix: str) -> None:
        target = self._file(prefix)
        if target == self.root.resolve():
            raise ValueError("refusing to delete the whole audio store")
        await asyncio.to_thread(shutil.rmtree, target, True)


def wav_header(data_bytes: int, sample_rate: int = SAMPLE_RATE) -> bytes:
    """The 44-byte header of a PCM16 mono WAV holding `data_bytes` of audio."""
    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_bytes,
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
        data_bytes,
    )


def wav_bytes(pcm: bytes, sample_rate: int = SAMPLE_RATE) -> bytes:
    """PCM16 mono wrapped in a WAV header."""
    return wav_header(len(pcm), sample_rate) + pcm


WAV_HEADER_BYTES = 44


async def assemble_wav(store: AudioStore, sources: list[str | int], target: str) -> tuple[int, str]:
    """Join the PCM of WAV chunks, in order, into one WAV at `target`.

    A source is a stored WAV path, or an int: that many bytes of silence, which keeps
    later audio at its recorded time when a chunk is missing.

    Streams through a temporary file, so a two-hour lecture never sits in memory.
    Returns (size in bytes, SHA-256 of the file)."""

    def build() -> tuple[Path, int, str]:
        handle, name = tempfile.mkstemp(suffix=".wav")
        temp = Path(name)
        digest = hashlib.sha256()
        data_bytes = 0
        with open(handle, "wb") as out:
            out.write(bytes(WAV_HEADER_BYTES))
            for source in sources:
                if isinstance(source, int):
                    out.write(bytes(source))
                    data_bytes += source
                    continue
                with store.local_path(source).open("rb") as chunk:
                    chunk.seek(WAV_HEADER_BYTES)
                    while block := chunk.read(1 << 20):
                        out.write(block)
                        data_bytes += len(block)
            out.seek(0)
            out.write(wav_header(data_bytes))
        with temp.open("rb") as written:
            while block := written.read(1 << 20):
                digest.update(block)
        return temp, WAV_HEADER_BYTES + data_bytes, digest.hexdigest()

    temp, size, checksum = await asyncio.to_thread(build)
    try:
        await store.put_file(target, temp)
    finally:
        temp.unlink(missing_ok=True)
    return size, checksum
