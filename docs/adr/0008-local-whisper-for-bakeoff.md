# 0008. Local Whisper in the ASR bake-off

- Status: accepted
- Date: 2026-12-03

## Context

Milestone B is the ASR bake-off (blueprint sections 6 and 14). The blueprint lists Whisper
large-v3 among the batch candidates. The project owner is a student testing on their own
lectures and wants a zero-cost path: record on a phone, get a transcript on a PC. The dev
machine has an NVIDIA RTX 4060 Laptop GPU on Windows.

## Decision

- The bake-off includes a `whisper-local` batch provider built on **faster-whisper**
  (CTranslate2), default model **`large-v3-turbo`**, float16 on CUDA and int8 on CPU.
- CUDA runtime libraries come from the `nvidia-cublas-cu12` and `nvidia-cudnn-cu12` pip
  wheels in an optional `local` extra, so no system CUDA install is needed. On Windows the
  wheel DLL folders are registered with `os.add_dll_directory` at import time.
  `tool.uv.required-environments` limits locking to Windows and Linux x86_64.
- Course vocabulary is passed as a punctuated `initial_prompt` ("Glossary: a, b, c.").
  The `hotwords` option was tried and dropped: it removed casing and punctuation from the
  output.
- Decoding: beam 5, VAD filter on, `condition_on_previous_text=False` (stops repetition
  loops on long recordings), word timestamps on.
- `bakeoff transcribe` writes `.txt`, `.srt` and `.json` next to the audio, so the spike is
  also a usable personal tool before the product exists.
- CI does not install the `local` extra and skips real-model tests
  (`RUN_WHISPER_TESTS=1` enables them).

## Consequences

- Measured 25× real time on the RTX 4060: a 90-minute lecture takes about 4 minutes, at no
  cost. The first run downloads ~1.6 GB of model weights and ~1.3 GB of CUDA wheels.
- Whisper is batch-only. It is a candidate for the official (batch) transcript and a free
  fallback, not for the live view.
- If self-hosting is chosen for production, the same engine runs on a cloud GPU; that
  decision belongs to the bake-off results, not to this ADR.
