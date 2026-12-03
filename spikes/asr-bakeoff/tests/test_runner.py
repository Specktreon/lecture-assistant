from pathlib import Path

import pytest

from asr_bakeoff.audio import load_audio
from asr_bakeoff.providers.fake import FakeBatchProvider, FakeStreamingProvider
from asr_bakeoff.runner import discover, render_report, run_all, run_streaming

REFERENCE = "Backpropagation computes gradients. The learning rate matters."


def test_discover_skips_incomplete_folders(lectures_dir: Path) -> None:
    lectures = discover(lectures_dir)

    assert [lecture.name for lecture in lectures] == ["lecture-1"]
    assert lectures[0].terms == ["backpropagation", "learning rate"]


def test_perfect_fake_providers_score_zero_wer(lectures_dir: Path) -> None:
    results = run_all(
        lectures_dir,
        [FakeBatchProvider(REFERENCE)],
        [FakeStreamingProvider(REFERENCE, delay_s=0.5)],
        max_minutes=None,
        language=None,
        realtime=False,
    )

    batch, live = results
    assert (batch.mode, batch.wer, batch.term_recall) == ("batch", 0.0, 1.0)
    assert (live.mode, live.wer) == ("live", 0.0)
    assert live.latency_p50_s == pytest.approx(0.5, abs=0.2)


def test_report_has_rows_and_averages(lectures_dir: Path) -> None:
    results = run_all(
        lectures_dir,
        [FakeBatchProvider("wrong words entirely")],
        [],
        max_minutes=None,
        language=None,
    )

    report = render_report(results)
    assert "| lecture-1 | fake | batch |" in report
    assert "## Average per provider" in report
    assert "0.0%" in report  # term recall: no term recognised


async def test_streaming_paces_audio_at_real_time(lectures_dir: Path) -> None:
    lecture = discover(lectures_dir)[0]
    audio = load_audio(lecture.audio_path).trimmed(0.5)

    result = await run_streaming(
        FakeStreamingProvider(REFERENCE), lecture, audio, REFERENCE, None, realtime=True
    )

    assert result.processing_s >= 0.4
