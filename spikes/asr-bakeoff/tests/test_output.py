from pathlib import Path

from asr_bakeoff.output import srt_timestamp, to_srt, to_txt, write_outputs
from asr_bakeoff.providers.base import Segment, Transcript


def _transcript() -> Transcript:
    return Transcript(
        "fake",
        "fake",
        "en",
        [
            Segment(0.0, 2.5, "First sentence."),
            Segment(2.6, 4.0, "Second sentence."),
            Segment(3725.0, 3727.25, "After a long pause."),
        ],
    )


def test_srt_timestamp() -> None:
    assert srt_timestamp(3725.25) == "01:02:05,250"


def test_srt_blocks() -> None:
    srt = to_srt(_transcript())

    assert srt.startswith("1\n00:00:00,000 --> 00:00:02,500\nFirst sentence.\n")
    assert "3\n01:02:05,000 --> 01:02:07,250\nAfter a long pause." in srt


def test_txt_splits_paragraphs_on_pauses() -> None:
    txt = to_txt(_transcript())

    assert txt == ("[0:00:00] First sentence. Second sentence.\n\n[1:02:05] After a long pause.\n")


def test_write_outputs_next_to_audio(tmp_path: Path) -> None:
    audio = tmp_path / "lecture 3.m4a"
    paths = write_outputs(_transcript(), audio, None)

    assert [p.name for p in paths] == ["lecture 3.txt", "lecture 3.srt", "lecture 3.json"]
    assert all(p.read_text("utf-8") for p in paths)
