"""Command line: `bakeoff transcribe <audio>` and `bakeoff run <folder>`."""

import argparse
import sys
from pathlib import Path

from asr_bakeoff.audio import load_audio
from asr_bakeoff.output import write_outputs
from asr_bakeoff.registry import BATCH_PROVIDERS, STREAMING_PROVIDERS
from asr_bakeoff.runner import discover, render_report, run_all


def _read_terms(path: Path | None) -> list[str]:
    if path is None:
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.startswith("#")]


def _progress(done_s: float, total_s: float) -> None:
    percent = 100 * done_s / total_s if total_s else 100
    sys.stderr.write(
        f"\r  transcribed {done_s / 60:5.1f} / {total_s / 60:5.1f} min ({percent:3.0f}%)"
    )
    sys.stderr.flush()


def cmd_transcribe(args: argparse.Namespace) -> int:
    audio_path: Path = args.audio
    if not audio_path.is_file():
        print(f"error: no such file: {audio_path}", file=sys.stderr)
        return 2
    options: dict[str, object] = {}
    if args.provider == "whisper-local":
        options = {"model": args.model, "on_progress": _progress}
        if args.cpu:
            options["device"] = "cpu"
    provider = BATCH_PROVIDERS[args.provider](**options)

    print(f"Loading {audio_path.name} ...", file=sys.stderr)
    audio = load_audio(audio_path).trimmed(args.max_minutes * 60 if args.max_minutes else None)
    print(
        f"Audio: {audio.duration_s / 60:.1f} min. Transcribing with {provider.name} ...",
        file=sys.stderr,
    )

    transcript = provider.transcribe(audio, terms=_read_terms(args.terms), language=args.language)
    sys.stderr.write("\n")
    speed = audio.duration_s / transcript.processing_s if transcript.processing_s else 0
    print(
        f"Done in {transcript.processing_s / 60:.1f} min ({speed:.0f}x real time), "
        f"model {transcript.model}, language {transcript.language}.",
        file=sys.stderr,
    )
    for path in write_outputs(transcript, audio_path, args.out):
        print(path)
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    names = [n.strip() for n in args.providers.split(",") if n.strip()]
    unknown = [n for n in names if n not in BATCH_PROVIDERS and n not in STREAMING_PROVIDERS]
    if unknown:
        known = ", ".join(sorted({*BATCH_PROVIDERS, *STREAMING_PROVIDERS}))
        print(f"error: unknown provider(s) {unknown}. Known: {known}", file=sys.stderr)
        return 2
    if not discover(args.folder):
        print(
            f"error: no lecture folders with audio.* and reference.txt in {args.folder}",
            file=sys.stderr,
        )
        return 2
    batch = [BATCH_PROVIDERS[n]() for n in names if n in BATCH_PROVIDERS]
    streaming = [STREAMING_PROVIDERS[n]() for n in names if n in STREAMING_PROVIDERS]
    results = run_all(
        args.folder,
        batch,
        streaming,
        max_minutes=args.max_minutes,
        language=args.language,
        realtime=not args.fast,
        log=lambda m: print(m, file=sys.stderr),
    )
    args.out.write_text(render_report(results), encoding="utf-8", newline="\n")
    print(args.out)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bakeoff", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    t = sub.add_parser("transcribe", help="Transcribe one audio file to .txt, .srt and .json")
    t.add_argument("audio", type=Path, help="Audio file: m4a, mp3, wav, ...")
    t.add_argument("--provider", choices=sorted(BATCH_PROVIDERS), default="whisper-local")
    t.add_argument("--model", default="large-v3-turbo", help="Whisper model (whisper-local)")
    t.add_argument("--language", default=None, help="fr, en, ... (default: detect)")
    t.add_argument("--terms", type=Path, default=None, help="File with one course term per line")
    t.add_argument("--out", type=Path, default=None, help="Output folder (default: next to audio)")
    t.add_argument("--max-minutes", type=float, default=None, help="Only the first N minutes")
    t.add_argument("--cpu", action="store_true", help="Force CPU even if a GPU is available")
    t.set_defaults(func=cmd_transcribe)

    r = sub.add_parser("run", help="Score providers on lectures with reference transcripts")
    r.add_argument("folder", type=Path, help="Folder of lecture subfolders (see README)")
    r.add_argument("--providers", default="whisper-local", help="Comma-separated names")
    r.add_argument("--out", type=Path, default=Path("report.md"))
    r.add_argument("--language", default=None)
    r.add_argument("--max-minutes", type=float, default=None, help="Only the first N minutes")
    r.add_argument(
        "--fast",
        action="store_true",
        help="Do not pace live providers at real time (latency becomes meaningless)",
    )
    r.set_defaults(func=cmd_run)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result: int = args.func(args)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
