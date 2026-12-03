import json
import struct
import wave
from pathlib import Path

import pytest

from recorder_spike.session import (
    FRAME_BYTES,
    FrameError,
    Session,
    missing_ranges,
    parse_frame,
)


def frame(seq: int, fill: int = 1, samples: int = 1600) -> bytes:
    return struct.pack(">I", seq) + struct.pack(f"<{samples}h", *([fill] * samples))


def test_parse_frame() -> None:
    seq, pcm = parse_frame(frame(7))

    assert seq == 7
    assert len(pcm) == FRAME_BYTES


@pytest.mark.parametrize("bad", [b"", b"\0\0\0\1", b"\0\0\0\1\0", b"\0" * (4 + FRAME_BYTES + 2)])
def test_parse_frame_rejects_malformed(bad: bytes) -> None:
    with pytest.raises(FrameError):
        parse_frame(bad)


def test_missing_ranges() -> None:
    assert missing_ranges({0, 1, 4, 5, 9}, 9) == [(2, 3), (6, 8)]
    assert missing_ranges(set(), -1) == []
    assert missing_ranges({1}, 1) == [(0, 0)]


def test_out_of_order_and_duplicates(tmp_path: Path) -> None:
    session = Session("session-0001", tmp_path / "s")

    assert session.add_frame(*parse_frame(frame(1)))
    assert session.highest_contiguous == -1
    assert session.add_frame(*parse_frame(frame(0)))
    assert not session.add_frame(*parse_frame(frame(0)))

    assert session.highest_contiguous == 1
    assert session.duplicates == 1


def test_finalize_writes_wav_with_silence_for_gaps(tmp_path: Path) -> None:
    session = Session("session-0001", tmp_path / "s")
    for seq in (0, 1, 3):
        session.add_frame(*parse_frame(frame(seq, fill=1000)))
    session.add_event({"name": "capture_gap", "detail": {"duration_ms": 2500}})

    summary = session.finalize()

    assert summary["duration_ms"] == 400
    assert summary["network_gaps"] == [{"from_seq": 2, "to_seq": 2, "from_ms": 200, "to_ms": 300}]
    assert summary["lost_audio_ms"] == 100 + 2500
    with wave.open(str(tmp_path / "s" / "audio.wav"), "rb") as w:
        assert (w.getframerate(), w.getnchannels(), w.getnframes()) == (16000, 1, 6400)
        pcm = w.readframes(6400)
    silence = pcm[2 * FRAME_BYTES : 3 * FRAME_BYTES]
    assert silence == b"\0" * FRAME_BYTES
    report = json.loads((tmp_path / "s" / "gaps.json").read_text("utf-8"))
    assert report["events"][0]["name"] == "capture_gap"


def test_short_final_frame_is_not_padded(tmp_path: Path) -> None:
    session = Session("session-0001", tmp_path / "s")
    session.add_frame(*parse_frame(frame(0)))
    session.add_frame(*parse_frame(frame(1, samples=800)))

    assert session.finalize()["duration_ms"] == 150


def test_state_survives_server_restart(tmp_path: Path) -> None:
    first = Session("session-0001", tmp_path / "s")
    for seq in (0, 1, 2):
        first.add_frame(*parse_frame(frame(seq)))

    restarted = Session("session-0001", tmp_path / "s")

    assert restarted.highest_contiguous == 2
    assert not restarted.add_frame(*parse_frame(frame(1)))
