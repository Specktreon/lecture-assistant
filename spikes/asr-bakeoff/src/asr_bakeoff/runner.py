"""`bakeoff run`: score providers on a folder of lectures and write a Markdown report.

Folder layout, one subfolder per lecture:
    data/<lecture>/audio.(m4a|mp3|wav|...)   the recording
    data/<lecture>/reference.txt             human-checked transcript of that audio
    data/<lecture>/terms.txt                 optional, one course term per line
"""

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from asr_bakeoff.audio import Audio, load_audio
from asr_bakeoff.metrics import cer, percentile, term_recall, wer
from asr_bakeoff.providers.base import BatchProvider, StreamingProvider

AUDIO_SUFFIXES = (".m4a", ".mp3", ".wav", ".flac", ".ogg", ".opus", ".aac", ".mp4")
CHUNK_MS = 100


@dataclass(frozen=True)
class Lecture:
    name: str
    audio_path: Path
    reference: str
    terms: list[str]


@dataclass(frozen=True)
class Result:
    lecture: str
    provider: str
    mode: str  # "live" or "batch"
    audio_s: float
    wer: float
    cer: float
    term_recall: float | None
    latency_p50_s: float | None
    latency_p95_s: float | None
    processing_s: float


def discover(folder: Path) -> list[Lecture]:
    lectures = []
    for sub in sorted(p for p in folder.iterdir() if p.is_dir()):
        audio = next(
            (
                p
                for p in sorted(sub.iterdir())
                if p.suffix.lower() in AUDIO_SUFFIXES and p.stem == "audio"
            ),
            None,
        )
        reference = sub / "reference.txt"
        if audio is None or not reference.is_file():
            continue
        terms_file = sub / "terms.txt"
        terms = []
        if terms_file.is_file():
            terms = [
                t.strip()
                for t in terms_file.read_text("utf-8").splitlines()
                if t.strip() and not t.startswith("#")
            ]
        lectures.append(Lecture(sub.name, audio, reference.read_text("utf-8"), terms))
    return lectures


def _reference_for(audio: Audio, full_audio_s: float, reference: str) -> str:
    """With --max-minutes, keep the same share of the reference (approximation)."""
    if audio.duration_s >= full_audio_s or full_audio_s == 0:
        return reference
    words = reference.split()
    return " ".join(words[: round(len(words) * audio.duration_s / full_audio_s)])


def run_batch(
    provider: BatchProvider, lecture: Lecture, audio: Audio, reference: str, language: str | None
) -> Result:
    transcript = provider.transcribe(audio, terms=lecture.terms, language=language)
    hyp = transcript.text
    return Result(
        lecture.name,
        provider.name,
        "batch",
        audio.duration_s,
        wer(reference, hyp),
        cer(reference, hyp),
        term_recall(reference, hyp, lecture.terms),
        None,
        None,
        transcript.processing_s,
    )


async def _paced(chunks: list[bytes], chunk_ms: int, realtime: bool) -> AsyncIterator[bytes]:
    started = time.perf_counter()
    for i, chunk in enumerate(chunks):
        if realtime:
            delay = started + i * chunk_ms / 1000 - time.perf_counter()
            if delay > 0:
                await asyncio.sleep(delay)
        yield chunk


async def run_streaming(
    provider: StreamingProvider,
    lecture: Lecture,
    audio: Audio,
    reference: str,
    language: str | None,
    realtime: bool = True,
) -> Result:
    started = time.perf_counter()
    texts: list[str] = []
    latencies: list[float] = []
    stream = provider.stream(
        _paced(audio.chunks(CHUNK_MS), CHUNK_MS, realtime),
        chunk_ms=CHUNK_MS,
        terms=lecture.terms,
        language=language,
    )
    async for event in stream:
        texts.append(event.text)
        latencies.append(event.latency_s)
    hyp = " ".join(texts)
    return Result(
        lecture.name,
        provider.name,
        "live",
        audio.duration_s,
        wer(reference, hyp),
        cer(reference, hyp),
        term_recall(reference, hyp, lecture.terms),
        percentile(latencies, 50),
        percentile(latencies, 95),
        time.perf_counter() - started,
    )


def run_all(
    folder: Path,
    batch: list[BatchProvider],
    streaming: list[StreamingProvider],
    *,
    max_minutes: float | None,
    language: str | None,
    realtime: bool = True,
    log: Callable[[str], None] = lambda _: None,
) -> list[Result]:
    results = []
    for lecture in discover(folder):
        full = load_audio(lecture.audio_path)
        audio = full.trimmed(max_minutes * 60 if max_minutes else None)
        reference = _reference_for(audio, full.duration_s, lecture.reference)
        for b in batch:
            log(f"{lecture.name}: {b.name} (batch)")
            results.append(run_batch(b, lecture, audio, reference, language))
        for s in streaming:
            log(f"{lecture.name}: {s.name} (live, {audio.duration_s / 60:.1f} min at real time)")
            results.append(
                asyncio.run(run_streaming(s, lecture, audio, reference, language, realtime))
            )
    return results


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:.1f}%"


def _sec(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f} s"


def render_report(results: list[Result]) -> str:
    lines = [
        "# ASR bake-off report",
        "",
        f"Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC. WER/CER on normalized text "
        "(lowercase, no punctuation). Term recall = glossary terms in the reference that "
        "the provider also got. Latency = time from end of a segment's audio to its final text.",
        "",
        "| Lecture | Provider | Mode | Audio | WER | CER | Term recall "
        "| Latency p50 | Latency p95 | Processing |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| {r.lecture} | {r.provider} | {r.mode} | {r.audio_s / 60:.1f} min | {_pct(r.wer)} | "
        f"{_pct(r.cer)} | {_pct(r.term_recall)} | {_sec(r.latency_p50_s)} | "
        f"{_sec(r.latency_p95_s)} | {r.processing_s / 60:.1f} min |"
        for r in results
    ]
    lines += [
        "",
        "## Average per provider",
        "",
        "| Provider | Mode | Lectures | WER | CER | Term recall |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    groups: dict[tuple[str, str], list[Result]] = {}
    for r in results:
        groups.setdefault((r.provider, r.mode), []).append(r)
    for (provider, mode), rs in groups.items():
        recalls = [r.term_recall for r in rs if r.term_recall is not None]
        avg_recall = sum(recalls) / len(recalls) if recalls else None
        lines.append(
            f"| {provider} | {mode} | {len(rs)} | {_pct(sum(r.wer for r in rs) / len(rs))} | "
            f"{_pct(sum(r.cer for r in rs) / len(rs))} | {_pct(avg_recall)} |"
        )
    return "\n".join(lines) + "\n"
