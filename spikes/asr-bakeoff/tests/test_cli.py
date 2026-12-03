from pathlib import Path

import pytest

from asr_bakeoff.cli import main


def test_transcribe_with_fake_writes_three_files(tone_wav: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"

    assert main(["transcribe", str(tone_wav), "--provider", "fake", "--out", str(out)]) == 0

    assert sorted(p.name for p in out.iterdir()) == ["tone.json", "tone.srt", "tone.txt"]
    assert "fake transcript" in (out / "tone.txt").read_text("utf-8")


def test_transcribe_missing_file(tmp_path: Path) -> None:
    assert main(["transcribe", str(tmp_path / "nope.m4a"), "--provider", "fake"]) == 2


def test_run_writes_report(lectures_dir: Path, tmp_path: Path) -> None:
    report = tmp_path / "report.md"

    code = main(
        [
            "run",
            str(lectures_dir),
            "--providers",
            "fake,fake-stream",
            "--fast",
            "--out",
            str(report),
        ]
    )

    assert code == 0
    assert "fake-stream" in report.read_text("utf-8")


def test_run_rejects_unknown_provider(lectures_dir: Path) -> None:
    assert main(["run", str(lectures_dir), "--providers", "nope"]) == 2


def test_run_rejects_empty_folder(tmp_path: Path) -> None:
    assert main(["run", str(tmp_path), "--providers", "fake"]) == 2


def test_help_lists_commands(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--help"])
    assert "transcribe" in capsys.readouterr().out
