"""Local Whisper (faster-whisper / CTranslate2). Free, runs on this machine.

Uses the NVIDIA GPU when CUDA works, otherwise the CPU (much slower).
Install with: uv sync --extra local
"""

import os

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
import sys
import time
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from asr_bakeoff.audio import Audio
from asr_bakeoff.providers.base import Segment, Transcript, Word

DEFAULT_MODEL = "large-v3-turbo"


def _register_nvidia_dlls() -> None:
    """On Windows, make the pip-installed cuBLAS/cuDNN DLLs findable by CTranslate2."""
    if sys.platform != "win32":
        return
    for package in ("nvidia.cublas", "nvidia.cudnn"):
        try:
            spec = find_spec(package)
        except ModuleNotFoundError:
            continue
        if spec is None or not spec.submodule_search_locations:
            continue
        for location in spec.submodule_search_locations:
            bin_dir = Path(location) / "bin"
            if bin_dir.is_dir():
                os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"


def glossary_prompt(terms: list[str]) -> str | None:
    if not terms:
        return None
    return "Glossary: " + ", ".join(t[:1].upper() + t[1:] for t in terms) + "."


def pick_device() -> tuple[str, str]:
    """(device, compute_type): float16 on GPU, int8 on CPU."""
    _register_nvidia_dlls()
    import ctranslate2

    if ctranslate2.get_cuda_device_count() > 0:
        return "cuda", "float16"
    return "cpu", "int8"


class WhisperLocalProvider:
    name = "whisper-local"

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        device: str | None = None,
        on_progress: Any = None,
    ) -> None:
        self.model_name = model
        self._device = device
        self._on_progress = on_progress
        self._model: Any = None
        self.device = ""
        self.compute_type = ""

    def _load(self) -> Any:
        if self._model is None:
            from faster_whisper import WhisperModel

            device, compute_type = pick_device()
            if self._device is not None:
                device = self._device
                compute_type = "float16" if device == "cuda" else "int8"
            self.device, self.compute_type = device, compute_type
            self._model = WhisperModel(self.model_name, device=device, compute_type=compute_type)
        return self._model

    def transcribe(self, audio: Audio, *, terms: list[str], language: str | None) -> Transcript:
        model = self._load()
        started = time.perf_counter()
        segments_iter, info = model.transcribe(
            audio.as_float32(),
            language=language,
            beam_size=5,
            vad_filter=True,  # skip silences: faster, and fewer hallucinations on noise
            condition_on_previous_text=False,  # avoids repetition loops on long lectures
            word_timestamps=True,
            # A punctuated prompt teaches spelling without the lowercase, unpunctuated
            # output that faster-whisper's `hotwords` option produced in our test.
            initial_prompt=glossary_prompt(terms),
        )
        segments: list[Segment] = []
        for seg in segments_iter:
            words = tuple(Word(w.start, w.end, w.word.strip()) for w in (seg.words or []))
            segments.append(Segment(seg.start, seg.end, seg.text.strip(), words))
            if self._on_progress is not None:
                self._on_progress(seg.end, audio.duration_s)
        return Transcript(
            provider=self.name,
            model=f"{self.model_name} ({self.device}, {self.compute_type})",
            language=info.language,
            segments=segments,
            processing_s=time.perf_counter() - started,
        )
