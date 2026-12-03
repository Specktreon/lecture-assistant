"""Write a transcript as .txt (readable), .srt (subtitles) and .json (segments + words)."""

import json
from dataclasses import asdict
from pathlib import Path

from asr_bakeoff.providers.base import Transcript


def srt_timestamp(seconds: float) -> str:
    total_ms = max(0, round(seconds * 1000))
    hours, rest = divmod(total_ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, ms = divmod(rest, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{ms:03}"


def clock(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 3600:d}:{whole % 3600 // 60:02d}:{whole % 60:02d}"


def to_txt(transcript: Transcript, paragraph_gap_s: float = 2.0) -> str:
    """Paragraphs split on pauses, each starting with a [h:mm:ss] marker."""
    lines: list[str] = []
    paragraph: list[str] = []
    paragraph_start = 0.0
    previous_end: float | None = None
    for seg in transcript.segments:
        if previous_end is not None and seg.start_s - previous_end >= paragraph_gap_s:
            lines.append(f"[{clock(paragraph_start)}] {' '.join(paragraph)}")
            paragraph = []
        if not paragraph:
            paragraph_start = seg.start_s
        paragraph.append(seg.text.strip())
        previous_end = seg.end_s
    if paragraph:
        lines.append(f"[{clock(paragraph_start)}] {' '.join(paragraph)}")
    return "\n\n".join(lines) + "\n"


def to_srt(transcript: Transcript) -> str:
    blocks = [
        f"{i}\n{srt_timestamp(seg.start_s)} --> {srt_timestamp(seg.end_s)}\n{seg.text.strip()}\n"
        for i, seg in enumerate(transcript.segments, start=1)
    ]
    return "\n".join(blocks)


def to_json(transcript: Transcript) -> str:
    return json.dumps(asdict(transcript), ensure_ascii=False, indent=2) + "\n"


def write_outputs(transcript: Transcript, audio_path: Path, out_dir: Path | None) -> list[Path]:
    target_dir = out_dir or audio_path.parent
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = target_dir / audio_path.stem
    written = []
    for suffix, content in (
        (".txt", to_txt(transcript)),
        (".srt", to_srt(transcript)),
        (".json", to_json(transcript)),
    ):
        path = stem.with_suffix(suffix)
        path.write_text(content, encoding="utf-8", newline="\n")
        written.append(path)
    return written
