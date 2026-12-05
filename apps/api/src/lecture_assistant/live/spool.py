"""On-disk buffer of received frames for one recording (survives an ingest restart).

Frames land at their position (`seq`) inside 30-second chunk files, so order and
duplicates do not matter. `received.idx` lists every sequence number written, which is
how a restarted ingest knows what it already has.
"""

import shutil
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

from lecture_assistant.ai.asr import FRAME_BYTES

CHUNK_FRAMES = 300  # 30 s of 100 ms frames
MAX_SEQ = 24 * 3600 * 10  # one day of frames: anything above is a bad client


def chunk_of(seq: int) -> int:
    return seq // CHUNK_FRAMES


@dataclass
class Spool:
    root: Path
    received: set[int] = field(default_factory=set)
    # Highest seq with every earlier frame present; -1 when frame 0 is missing.
    contiguous: int = -1
    # Open files, kept between writes: reopening them costs milliseconds per frame.
    _files: dict[int, BinaryIO] = field(default_factory=dict)
    _index: BinaryIO | None = None

    @classmethod
    def open(cls, root: Path) -> "Spool":
        root.mkdir(parents=True, exist_ok=True)
        spool = cls(root)
        index = root / "received.idx"
        if index.exists():
            data = index.read_bytes()
            usable = len(data) - len(data) % 4
            spool.received = {s for (s,) in struct.iter_unpack(">I", data[:usable])}
            spool._advance()
        return spool

    def _advance(self) -> None:
        while self.contiguous + 1 in self.received:
            self.contiguous += 1

    def _chunk_file(self, index: int) -> Path:
        return self.root / f"chunk-{index:06d}.pcm"

    def write(self, seq: int, pcm: bytes) -> bool:
        """Store a frame; False if it was already there (a resend)."""
        if not 0 <= seq < MAX_SEQ or len(pcm) != FRAME_BYTES:
            raise ValueError("bad frame")
        if seq in self.received:
            return False
        handle = self._chunk_handle(chunk_of(seq))
        handle.seek((seq % CHUNK_FRAMES) * FRAME_BYTES)
        handle.write(pcm)
        handle.flush()  # to the OS: survives a crash of this process
        if self._index is None:
            self._index = (self.root / "received.idx").open("ab")
        self._index.write(struct.pack(">I", seq))
        self._index.flush()
        self.received.add(seq)
        self._advance()
        return True

    def _chunk_handle(self, index: int) -> BinaryIO:
        handle = self._files.get(index)
        if handle is None:
            path = self._chunk_file(index)
            handle = path.open("r+b" if path.exists() else "w+b")
            # Recording moves forward: keep only the latest two chunks open.
            for old in sorted(self._files)[:-1]:
                self._files.pop(old).close()
            self._files[index] = handle
        return handle

    def read(self, seq_from: int, seq_to: int) -> tuple[bytes, int]:
        """Frames seq_from..seq_to (one chunk at most), silence for missing ones,
        and how many were missing."""
        if chunk_of(seq_from) != chunk_of(seq_to):
            raise ValueError("read spans chunks")
        path = self._chunk_file(chunk_of(seq_from))
        raw = path.read_bytes() if path.exists() else b""
        out = bytearray()
        missing = 0
        for seq in range(seq_from, seq_to + 1):
            start = (seq % CHUNK_FRAMES) * FRAME_BYTES
            if seq in self.received and len(raw) >= start + FRAME_BYTES:
                out += raw[start : start + FRAME_BYTES]
            else:
                out += bytes(FRAME_BYTES)
                missing += 1
        return bytes(out), missing

    def drop_chunk(self, index: int) -> None:
        handle = self._files.pop(index, None)
        if handle is not None:
            handle.close()
        self._chunk_file(index).unlink(missing_ok=True)

    def close(self) -> None:
        for handle in self._files.values():
            handle.close()
        self._files.clear()
        if self._index is not None:
            self._index.close()
            self._index = None

    def destroy(self) -> None:
        self.close()
        shutil.rmtree(self.root, ignore_errors=True)

    def missing_ranges(self, last_seq: int) -> list[tuple[int, int]]:
        """Runs of absent frames up to last_seq, as (first, last) inclusive."""
        ranges: list[tuple[int, int]] = []
        start: int | None = None
        for seq in range(last_seq + 1):
            if seq not in self.received:
                start = seq if start is None else start
            elif start is not None:
                ranges.append((start, seq - 1))
                start = None
        if start is not None:
            ranges.append((start, last_seq))
        return ranges
