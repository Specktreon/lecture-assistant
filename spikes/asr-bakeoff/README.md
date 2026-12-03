# ASR bake-off spike

Milestone B, throwaway. Two commands:

- `bakeoff transcribe <audio>`: turn one recording into a transcript, free, on this PC.
- `bakeoff run <folder>`: score speech-to-text providers against human reference
  transcripts (WER, CER, glossary-term recall, live latency) and write `report.md`.

Never imported by `apps/`. The production adapters get built properly in later phases.

## Setup

Needs [uv](https://docs.astral.sh/uv/). Works on Windows, Linux and macOS.

```powershell
cd spikes/asr-bakeoff
uv sync --extra local   # local Whisper + NVIDIA CUDA libraries (~1.3 GB)
```

The first transcription downloads the Whisper `large-v3-turbo` model (~1.6 GB) into the
Hugging Face cache (`~/.cache/huggingface`). An NVIDIA GPU is used automatically when
available; otherwise the CPU (much slower). Measured on an RTX 4060 Laptop GPU:
**25× real time**, so a 90-minute lecture takes about 4 minutes.

## Transcribe a lecture recorded on your phone

1. Record with the iPhone **Voice Memos** app (teacher's permission first; phone close to
   the teacher). Copy the `.m4a` to the PC.
2. Run:

   ```powershell
   uv run bakeoff transcribe "D:\Lectures\ML-lecture-3.m4a" --language fr --terms terms.txt
   ```

3. Next to the audio you get:
   - `ML-lecture-3.txt`: paragraphs with `[h:mm:ss]` markers
   - `ML-lecture-3.srt`: subtitles (open the audio in VLC and add the subtitle file)
   - `ML-lecture-3.json`: segments with word timings

Options: `--language fr|en|...` (default: detect), `--terms file` (one course term per
line; improves spelling), `--model` (default `large-v3-turbo`), `--max-minutes N` (try
on the first minutes), `--cpu`, `--out folder`.

## Compare providers

Data layout, one folder per lecture (`data/` is git-ignored: recordings are personal data):

```
data/ml-lecture-3/audio.m4a       the recording
data/ml-lecture-3/reference.txt   corrected transcript of that audio (or of its first N min)
data/ml-lecture-3/terms.txt       optional: one term per line, '#' for comments
```

Make a reference cheaply: run `transcribe`, then correct the `.txt` by ear for 10 to 30
minutes, and use `--max-minutes` with the same length.

```powershell
uv run bakeoff run data --providers whisper-local,voxtral-batch --max-minutes 20
```

| Provider              | Mode         | Cost                                        | Needs             |
| --------------------- | ------------ | ------------------------------------------- | ----------------- |
| `whisper-local`       | batch        | free                                        | `--extra local`   |
| `voxtral-batch`       | batch        | ~0.0035 USD/min (Voxtral Mini Transcribe 3) | `MISTRAL_API_KEY` |
| `fake`, `fake-stream` | batch / live | free                                        | nothing (tests)   |

Live providers are fed audio at real time (`--fast` disables pacing for tests; latency is
then meaningless). Metrics:

- **WER / CER**: jiwer on normalized text (NFKC, lowercase, punctuation removed,
  apostrophes and dashes to spaces, accents kept).
- **Term recall**: share of glossary-term occurrences in the reference also present in
  the output.
- **Latency p50 / p95** (live only): time from the end of a segment's audio to its final
  text.

Set a spending cap in the Mistral console before using a paid provider.
`MISTRAL_BASE_URL=https://api.eu.mistral.ai` selects EU processing (+10 %).

## Adding a provider

Implement `BatchProvider.transcribe()` or `StreamingProvider.stream()` from
`src/asr_bakeoff/providers/base.py`, register it in `registry.py`, and add a test with a
mocked transport (see `tests/test_voxtral.py`). Planned: Soniox, Gladia, Deepgram,
Voxtral Realtime (blocked: its WebSocket protocol is not documented yet, see ADR 0009),
Parakeet.

## Tests

```powershell
uv run pytest                          # no model download, no API key
$env:RUN_WHISPER_TESTS = "1"; uv run pytest   # also runs real Whisper (tiny model)
```
