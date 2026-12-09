"""Live recognition with local Whisper (faster-whisper), free on the teacher's own GPU.

Whisper is not a streaming model, so this stream cuts speech at pauses (ADR 0018):

- a simple energy detector with an adaptive noise floor decides which frames are speech;
- while someone speaks, the sentence so far is re-transcribed about once a second and
  sent as a partial;
- after 700 ms of silence, or 15 s of continuous speech, the sentence is transcribed with
  a wider beam and sent as a final.

Install with `uv sync --extra whisper`. Without it, choosing this provider fails at start.
"""

import asyncio
import math
import os
import sys
import threading
import wave
from array import array
from collections import deque
from dataclasses import dataclass, field
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from lecture_assistant.ai.asr import FRAME_BYTES, FRAME_MS, SAMPLE_RATE, AsrEvent
from lecture_assistant.ai.batch import BatchSegment, BatchWord

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

DEFAULT_MODEL = "large-v3-turbo"
PREROLL_FRAMES = 3  # keep 300 ms before the first speech frame
END_SILENCE_FRAMES = 7  # 700 ms of silence ends a sentence
MAX_SENTENCE_FRAMES = 150  # 15 s: force a final so text keeps flowing
PARTIAL_EVERY_FRAMES = 10  # re-transcribe the sentence about once a second
MIN_SPEECH_FRAMES = 3  # ignore clicks shorter than 300 ms
ABSOLUTE_THRESHOLD = 250.0  # RMS on the int16 scale
NOISE_FACTOR = 3.0
FLOOR_RISE = 1.002  # per 100 ms frame
MIN_CONFIDENCE = 0.35  # finals below this, with high no-speech probability, are dropped


def frame_rms(pcm: bytes) -> float:
    samples = array("h")
    samples.frombytes(pcm[: len(pcm) - len(pcm) % 2])
    if sys.byteorder == "big":
        samples.byteswap()
    if not samples:
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples))


@dataclass
class SpeechDetector:
    """Energy-based voice activity with a noise floor that follows the room.

    The floor drops quickly to quieter frames and creeps up (about 2 % a second)
    otherwise, so a steady fan stops counting as speech after a while, while the
    pauses of a speaker keep pulling it back down."""

    noise_floor: float = 100.0

    def is_speech(self, pcm: bytes) -> bool:
        rms = frame_rms(pcm)
        speech = rms > max(ABSOLUTE_THRESHOLD, self.noise_floor * NOISE_FACTOR)
        if rms < self.noise_floor:
            self.noise_floor = 0.9 * self.noise_floor + 0.1 * rms
        else:
            self.noise_floor = min(self.noise_floor * FLOOR_RISE, rms)
        return speech


def _register_nvidia_dlls() -> None:
    """On Windows, make the pip-installed cuBLAS/cuDNN DLLs findable by CTranslate2."""
    # This API only exists on Windows. The capability check also keeps this code
    # type-checkable on macOS/Linux, whose os stubs omit the Windows-only API.
    add_dll_directory = getattr(os, "add_dll_directory", None)
    if add_dll_directory is None:
        return
    for package in ("nvidia.cublas", "nvidia.cudnn"):
        try:
            spec = find_spec(package)
        except ModuleNotFoundError:
            continue
        for location in (spec.submodule_search_locations or []) if spec else []:
            bin_dir = Path(location) / "bin"
            if bin_dir.is_dir():
                add_dll_directory(str(bin_dir))
                os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"


class WhisperModelHolder:
    """Loads the model once per process; one transcription at a time (one GPU)."""

    def __init__(self, model_name: str, device: str) -> None:
        self.model_name = model_name
        self.device = device
        self._model: Any = None
        self._lock = threading.Lock()

    def _load(self) -> Any:
        if self._model is None:
            _register_nvidia_dlls()
            import ctranslate2  # noqa: PLC0415 - optional extra
            from faster_whisper import WhisperModel  # noqa: PLC0415 - optional extra

            device = self.device
            if device == "auto":
                device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
            compute_type = "float16" if device == "cuda" else "int8"
            self._model = WhisperModel(self.model_name, device=device, compute_type=compute_type)
        return self._model

    def transcribe(self, pcm: bytes, language: str, *, final: bool) -> tuple[str, float, float]:
        """(text, confidence, no_speech_probability). Blocking: call from a thread."""
        import numpy as np  # noqa: PLC0415 - installed with faster-whisper

        audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        with self._lock:
            model = self._load()
            segments, _info = model.transcribe(
                audio,
                language=language,
                beam_size=5 if final else 1,
                vad_filter=False,
                condition_on_previous_text=False,
                without_timestamps=True,
            )
            parts = list(segments)
        text = " ".join(part.text.strip() for part in parts).strip()
        if not parts:
            return "", 0.0, 1.0
        confidence = sum(math.exp(part.avg_logprob) for part in parts) / len(parts)
        no_speech = max(part.no_speech_prob for part in parts)
        return text, confidence, no_speech


@dataclass
class WhisperStream:
    holder: WhisperModelHolder
    language: str
    position_ms: int
    detector: SpeechDetector = field(default_factory=SpeechDetector)
    _preroll: deque[bytes] = field(default_factory=lambda: deque(maxlen=PREROLL_FRAMES))
    _sentence: bytearray = field(default_factory=bytearray)
    _sentence_start_ms: int = 0
    _speech_frames: int = 0
    _silent_run: int = 0
    _since_partial: int = 0

    @property
    def _in_sentence(self) -> bool:
        return bool(self._sentence)

    async def _run(self, pcm: bytes, *, final: bool) -> tuple[str, float, float]:
        return await asyncio.to_thread(self.holder.transcribe, pcm, self.language, final=final)

    async def feed(self, pcm: bytes) -> list[AsrEvent]:
        events: list[AsrEvent] = []
        for offset in range(0, len(pcm) - FRAME_BYTES + 1, FRAME_BYTES):
            frame = pcm[offset : offset + FRAME_BYTES]
            self.position_ms += FRAME_MS
            events.extend(await self._frame(frame))
        return events

    async def _frame(self, frame: bytes) -> list[AsrEvent]:
        speech = self.detector.is_speech(frame)
        if not self._in_sentence:
            if not speech:
                self._preroll.append(frame)
                return []
            self._sentence_start_ms = self.position_ms - FRAME_MS * (len(self._preroll) + 1)
            self._sentence.extend(b"".join(self._preroll))
            self._preroll.clear()
            self._speech_frames = self._silent_run = self._since_partial = 0
        self._sentence.extend(frame)
        self._since_partial += 1
        if speech:
            self._speech_frames += 1
            self._silent_run = 0
        else:
            self._silent_run += 1
        frames = len(self._sentence) // FRAME_BYTES
        if self._silent_run >= END_SILENCE_FRAMES or frames >= MAX_SENTENCE_FRAMES:
            return await self._finish(trailing_silence=self._silent_run)
        if self._since_partial >= PARTIAL_EVERY_FRAMES:
            self._since_partial = 0
            text, _confidence, _no_speech = await self._run(bytes(self._sentence), final=False)
            if text:
                return [AsrEvent(False, text, self._sentence_start_ms, self.position_ms)]
        return []

    async def _finish(self, trailing_silence: int) -> list[AsrEvent]:
        audio, start = bytes(self._sentence), self._sentence_start_ms
        speech_frames = self._speech_frames
        self._sentence.clear()
        self._speech_frames = self._silent_run = self._since_partial = 0
        if speech_frames < MIN_SPEECH_FRAMES:
            return []
        text, confidence, no_speech = await self._run(audio, final=True)
        if not text or (confidence < MIN_CONFIDENCE and no_speech > 0.6):
            return []
        end = self.position_ms - trailing_silence * FRAME_MS
        return [AsrEvent(True, text, start, end, round(confidence, 3))]

    async def flush(self) -> list[AsrEvent]:
        if not self._in_sentence:
            return []
        return await self._finish(trailing_silence=self._silent_run)

    async def aclose(self) -> None:
        self._sentence.clear()


class WhisperStreamingASR:
    name = "whisper"

    def __init__(self, model_name: str = DEFAULT_MODEL, device: str = "auto") -> None:
        self.holder = WhisperModelHolder(model_name, device)

    def open(self, *, language: str, offset_ms: int) -> WhisperStream:
        # Whisper wants ISO 639-1 codes: "zh-Hans" -> "zh".
        return WhisperStream(self.holder, language.split("-", maxsplit=1)[0].lower(), offset_ms)

    def warm_up(self) -> None:
        """Load the model before the first lecture (blocking)."""
        self.holder.transcribe(b"\x00\x00" * SAMPLE_RATE, "en", final=False)


def _batch_segments(parts: list[Any]) -> list[BatchSegment]:
    """faster-whisper segments to ours, dropping likely hallucinations in silence."""
    out: list[BatchSegment] = []
    for part in parts:
        text = part.text.strip()
        confidence = math.exp(part.avg_logprob)
        if not text or (confidence < MIN_CONFIDENCE and part.no_speech_prob > 0.6):
            continue
        words = [
            BatchWord(
                w.word.strip(), round(w.start * 1000), round(w.end * 1000), round(w.probability, 3)
            )
            for w in (part.words or [])
            if w.word.strip()
        ]
        out.append(
            BatchSegment(
                round(part.start * 1000), round(part.end * 1000), text, round(confidence, 3), words
            )
        )
    return out


def _load_audio(audio: Path) -> Any:
    """The recording as float samples, read without PyAV.

    Master files are 16 kHz mono PCM16 WAV (ADR 0017), which the standard library reads.
    Passing a path would make faster-whisper decode it with PyAV, whose newer releases
    no longer match faster-whisper's call. Anything else still goes through the path.
    """
    import numpy as np  # noqa: PLC0415 - installed with faster-whisper

    with wave.open(str(audio), "rb") as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, SAMPLE_RATE):
            return str(audio)
        pcm = wav.readframes(wav.getnframes())
    return np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0


class WhisperBatchASR:
    """The whole recording in one careful pass: wide beam, voice detection, word times."""

    name = "whisper"

    def __init__(self, model_name: str = DEFAULT_MODEL, device: str = "auto") -> None:
        self.holder = WhisperModelHolder(model_name, device)

    @property
    def model(self) -> str:
        return f"faster-whisper/{self.holder.model_name}"

    def _run(self, audio: Path, language: str, prompt: str | None) -> list[BatchSegment]:
        with self.holder._lock:
            model = self.holder._load()
            segments, _info = model.transcribe(
                _load_audio(audio),
                language=language,
                beam_size=5,
                vad_filter=True,
                word_timestamps=True,
                condition_on_previous_text=False,
                initial_prompt=prompt,
            )
            parts = list(segments)
        return _batch_segments(parts)

    async def transcribe(
        self, audio: Path, *, language: str, duration_ms: int, prompt: str | None = None
    ) -> list[BatchSegment]:
        del duration_ms
        code = language.split("-", maxsplit=1)[0].lower()
        return await asyncio.to_thread(self._run, audio, code, prompt)
