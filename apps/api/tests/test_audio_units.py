"""Units without a database: spool, audio store, replay and Whisper segmentation."""

import json
import struct
from pathlib import Path

import pytest

from lecture_assistant.ai.asr import FRAME_BYTES
from lecture_assistant.ai.factory import build_streaming_asr
from lecture_assistant.ai.replay import ReplayASR, ScriptLine, demo_line, load_script
from lecture_assistant.ai.whisper_local import (
    SpeechDetector,
    WhisperModelHolder,
    WhisperStream,
    WhisperStreamingASR,
    frame_rms,
)
from lecture_assistant.live.spool import CHUNK_FRAMES, Spool
from lecture_assistant.live.storage import LocalAudioStore, wav_bytes
from tests.conftest import make_settings
from tests.live_support import frame

SILENCE = bytes(FRAME_BYTES)
LOUD = frame(0, level=4000)


# --- Spool -----------------------------------------------------------------------------


def test_spool_survives_reopening(tmp_path: Path) -> None:
    spool = Spool.open(tmp_path / "s")
    for seq in (0, 1, 2, 5, 301):
        assert spool.write(seq, frame(seq, level=seq + 1))
    assert not spool.write(1, frame(1, level=99))  # a resend keeps the first copy
    spool.close()

    again = Spool.open(tmp_path / "s")

    assert again.contiguous == 2
    assert again.received == {0, 1, 2, 5, 301}
    pcm, missing = again.read(0, 5)
    assert missing == 2
    assert pcm[FRAME_BYTES : FRAME_BYTES * 2] == frame(1, level=2)
    assert pcm[FRAME_BYTES * 3 : FRAME_BYTES * 5] == bytes(FRAME_BYTES * 2)
    assert again.missing_ranges(301) == [(3, 4), (6, 300)]
    again.destroy()
    assert not (tmp_path / "s").exists()


def test_spool_rejects_bad_frames_and_cross_chunk_reads(tmp_path: Path) -> None:
    spool = Spool.open(tmp_path / "s")
    with pytest.raises(ValueError, match="bad frame"):
        spool.write(0, b"x")
    with pytest.raises(ValueError, match="bad frame"):
        spool.write(10**9, SILENCE)
    with pytest.raises(ValueError, match="spans chunks"):
        spool.read(CHUNK_FRAMES - 1, CHUNK_FRAMES)
    spool.close()


def test_spool_ignores_a_torn_index_entry(tmp_path: Path) -> None:
    root = tmp_path / "s"
    root.mkdir()
    (root / "received.idx").write_bytes(struct.pack(">I", 0) + b"\x00\x00")  # crash mid-write

    assert Spool.open(root).received == {0}


def test_dropped_chunks_read_as_silence(tmp_path: Path) -> None:
    spool = Spool.open(tmp_path / "s")
    spool.write(0, LOUD)
    spool.drop_chunk(0)

    assert spool.read(0, 0) == (SILENCE, 1)
    spool.close()


# --- Audio store -----------------------------------------------------------------------


async def test_local_store_round_trip_and_path_escape(tmp_path: Path) -> None:
    store = LocalAudioStore(tmp_path / "audio")

    await store.put("a/b/0000000.wav", b"data")

    assert await store.get("a/b/0000000.wav") == b"data"
    with pytest.raises(ValueError, match="escapes"):
        await store.put("../outside.wav", b"x")


def test_wav_header() -> None:
    data = wav_bytes(LOUD)
    assert data[:4] == b"RIFF"
    assert data[8:16] == b"WAVEfmt "
    assert struct.unpack_from("<I", data, 24)[0] == 16_000
    assert struct.unpack_from("<I", data, 40)[0] == len(LOUD)
    assert data[44:] == LOUD


# --- Replay ----------------------------------------------------------------------------


async def test_replay_emits_partials_then_finals() -> None:
    asr = ReplayASR(
        [ScriptLine(0, 1_000, "un deux trois quatre"), ScriptLine(1_000, 2_000, "cinq")]
    )
    stream = asr.open(language="fr", offset_ms=0)

    half = await stream.feed(SILENCE * 5)
    done = await stream.feed(SILENCE * 6)

    assert [(e.final, e.text) for e in half] == [(False, "un deux")]
    assert [(e.final, e.text) for e in done if e.final] == [(True, "un deux trois quatre")]
    assert asr.opened == [stream]


async def test_replay_resumes_after_the_offset_and_flushes() -> None:
    script = [ScriptLine(0, 1_000, "avant"), ScriptLine(1_000, 3_000, "après la reprise")]
    stream = ReplayASR(script).open(language="fr", offset_ms=1_000)

    events = await stream.feed(SILENCE * 10)
    flushed = await stream.flush()
    await stream.aclose()

    assert all(e.text != "avant" for e in events)
    assert [(e.final, e.text, e.end_ms) for e in flushed] == [(True, "après la", 2_000)]
    with pytest.raises(RuntimeError):
        await stream.feed(SILENCE)


async def test_replay_demo_sentences_and_script_file(tmp_path: Path) -> None:
    stream = ReplayASR().open(language="fr", offset_ms=0)
    events = await stream.feed(SILENCE * 40)
    assert [e.text for e in events if e.final] == [demo_line(0).text]

    path = tmp_path / "script.json"
    path.write_text(json.dumps([{"start_ms": 0, "end_ms": 500, "text": "Salut"}]), "utf-8")
    assert load_script(path) == [ScriptLine(0, 500, "Salut")]
    settings = make_settings(asr_replay_script=path)
    asr = build_streaming_asr(settings)
    assert isinstance(asr, ReplayASR)
    assert asr.script == [ScriptLine(0, 500, "Salut")]


# --- Whisper segmentation (the model is faked) -------------------------------------------


class FakeHolder(WhisperModelHolder):
    def __init__(self) -> None:
        super().__init__("fake", "cpu")
        self.calls: list[tuple[int, bool]] = []

    def transcribe(self, pcm: bytes, language: str, *, final: bool) -> tuple[str, float, float]:
        self.calls.append((len(pcm) // FRAME_BYTES, final))
        return ("bonjour" if final else "bon"), 0.9, 0.01


def test_speech_detector_tracks_the_room() -> None:
    detector = SpeechDetector()
    assert frame_rms(LOUD) == pytest.approx(4000)
    assert not detector.is_speech(SILENCE)
    assert detector.is_speech(LOUD)
    noisy = frame(0, level=600)
    for _ in range(500):  # 50 s
        detector.is_speech(noisy)
    assert not detector.is_speech(noisy)  # steady fan noise becomes the floor


async def test_whisper_stream_cuts_sentences_at_pauses() -> None:
    holder = FakeHolder()
    stream = WhisperStream(holder, "fr", position_ms=10_000)

    events = await stream.feed(SILENCE * 5 + LOUD * 12 + SILENCE * 8)

    partials = [e for e in events if not e.final]
    finals = [e for e in events if e.final]
    assert [e.text for e in partials] == ["bon"]
    assert [(e.text, e.start_ms, e.end_ms) for e in finals] == [("bonjour", 10_200, 11_700)]
    assert holder.calls[-1] == (3 + 12 + 7, True)  # preroll + speech + the ending silence


async def test_whisper_stream_ignores_clicks_and_flushes() -> None:
    holder = FakeHolder()
    stream = WhisperStream(holder, "fr", position_ms=0)

    click = await stream.feed(LOUD * 2 + SILENCE * 8)
    await stream.feed(LOUD * 5)
    flushed = await stream.flush()
    await stream.aclose()

    assert click == []
    assert [e.text for e in flushed] == ["bonjour"]
    assert await stream.flush() == []


async def test_whisper_stream_forces_a_final_on_long_speech() -> None:
    stream = WhisperStream(FakeHolder(), "fr", position_ms=0)

    events = await stream.feed(LOUD * 160)

    assert sum(e.final for e in events) == 1


def test_whisper_language_codes() -> None:
    asr = WhisperStreamingASR("fake", "cpu")
    assert asr.open(language="zh-Hans", offset_ms=0).language == "zh"
    assert asr.open(language="FR", offset_ms=5).position_ms == 5
