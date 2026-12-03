"""Recording session state: frames by sequence number, acks, gaps, WAV output.

Wire format of one audio frame (binary WebSocket message):
    4 bytes  sequence number, unsigned, big-endian
    N bytes  PCM16 little-endian mono at 16 kHz (100 ms = 1600 samples = 3200 bytes)

Frames are written at offset `seq * FRAME_BYTES`, so resent or out-of-order frames land
in the right place. Frames never received become silence and are listed as gaps.
"""

import json
import struct
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SAMPLE_RATE = 16_000
FRAME_MS = 100
FRAME_BYTES = SAMPLE_RATE * FRAME_MS // 1000 * 2  # 3200
HEADER = struct.Struct(">I")
INDEX_ENTRY = struct.Struct(">IH")  # seq, payload length


class FrameError(ValueError):
    pass


def parse_frame(data: bytes) -> tuple[int, bytes]:
    if len(data) < HEADER.size + 2:
        raise FrameError(f"frame too short: {len(data)} bytes")
    pcm = data[HEADER.size :]
    if len(pcm) % 2:
        raise FrameError("PCM16 payload must have an even number of bytes")
    if len(pcm) > FRAME_BYTES:
        raise FrameError(f"frame payload over {FRAME_BYTES} bytes")
    (seq,) = HEADER.unpack_from(data)
    return seq, pcm


def missing_ranges(received: set[int], last_seq: int) -> list[tuple[int, int]]:
    """Inclusive (first, last) ranges of seq numbers in 0..last_seq never received."""
    ranges: list[tuple[int, int]] = []
    start: int | None = None
    for seq in range(last_seq + 1):
        if seq not in received:
            if start is None:
                start = seq
        elif start is not None:
            ranges.append((start, seq - 1))
            start = None
    if start is not None:
        ranges.append((start, last_seq))
    return ranges


@dataclass
class Session:
    session_id: str
    directory: Path
    received: set[int] = field(default_factory=set)
    duplicates: int = 0
    last_frame_len: dict[int, int] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)
    connections: int = 0
    started_at: float = field(default_factory=time.time)
    stopped: bool = False
    _contiguous: int = -1

    def __post_init__(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        self._pcm_path.touch(exist_ok=True)
        # Survive a server restart mid-recording: reload which frames are on disk.
        if self._index_path.exists():
            raw = self._index_path.read_bytes()
            for offset in range(0, len(raw) - len(raw) % 6, 6):
                seq, length = INDEX_ENTRY.unpack_from(raw, offset)
                self.received.add(seq)
                self.last_frame_len[seq] = length

    @property
    def _index_path(self) -> Path:
        return self.directory / "frames.idx"

    @property
    def _pcm_path(self) -> Path:
        return self.directory / "audio.pcm"

    @property
    def highest_contiguous(self) -> int:
        """Largest n such that every frame 0..n arrived; -1 if frame 0 is missing."""
        while self._contiguous + 1 in self.received:
            self._contiguous += 1
        return self._contiguous

    def add_frame(self, seq: int, pcm: bytes) -> bool:
        """Store a frame. Returns False for a duplicate (ignored)."""
        if seq in self.received:
            self.duplicates += 1
            return False
        with self._pcm_path.open("r+b") as f:
            f.seek(seq * FRAME_BYTES)
            f.write(pcm.ljust(FRAME_BYTES, b"\0"))
        with self._index_path.open("ab") as index:
            index.write(INDEX_ENTRY.pack(seq, len(pcm)))
        self.received.add(seq)
        self.last_frame_len[seq] = len(pcm)
        return True

    def add_event(self, event: dict[str, Any]) -> None:
        self.events.append({**event, "server_received_at": time.time()})

    def finalize(self) -> dict[str, Any]:
        """Write audio.wav and gaps.json; return the summary sent to the phone."""
        last_seq = max(self.received, default=-1)
        gaps = [
            {"from_seq": a, "to_seq": b, "from_ms": a * FRAME_MS, "to_ms": (b + 1) * FRAME_MS}
            for a, b in missing_ranges(self.received, last_seq)
        ]
        total_bytes = (last_seq + 1) * FRAME_BYTES
        if last_seq >= 0:  # trim padding of the final, possibly shorter, frame
            total_bytes -= FRAME_BYTES - self.last_frame_len.get(last_seq, FRAME_BYTES)
        with self._pcm_path.open("rb") as f:
            pcm = f.read(total_bytes).ljust(total_bytes, b"\0")
        with wave.open(str(self.directory / "audio.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SAMPLE_RATE)
            w.writeframes(pcm)
        duration_ms = total_bytes * 1000 // (SAMPLE_RATE * 2)
        capture_gaps = [e for e in self.events if e.get("name") == "capture_gap"]
        summary = {
            "session_id": self.session_id,
            "duration_ms": duration_ms,
            "frames_received": len(self.received),
            "duplicates_ignored": self.duplicates,
            "connections": self.connections,
            "network_gaps": gaps,
            "capture_gaps": capture_gaps,
            "lost_audio_ms": sum(g["to_ms"] - g["from_ms"] for g in gaps)
            + sum(int(e.get("detail", {}).get("duration_ms", 0)) for e in capture_gaps),
        }
        report = {**summary, "events": self.events}
        (self.directory / "gaps.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8", newline="\n"
        )
        self.stopped = True
        return summary
