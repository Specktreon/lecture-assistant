"""Provider names the CLI accepts. Real adapters are imported lazily so a missing
optional dependency only matters when that provider is used."""

from collections.abc import Callable
from typing import Any

from asr_bakeoff.providers.base import BatchProvider, StreamingProvider
from asr_bakeoff.providers.fake import FakeBatchProvider, FakeStreamingProvider


def _whisper_local(**options: Any) -> BatchProvider:
    try:
        from asr_bakeoff.providers.whisper_local import WhisperLocalProvider
    except ImportError as exc:  # pragma: no cover - depends on the local extra
        raise SystemExit("whisper-local needs the 'local' extra: uv sync --extra local") from exc
    return WhisperLocalProvider(**options)


def _voxtral_batch(**options: Any) -> BatchProvider:
    from asr_bakeoff.providers.voxtral import VoxtralBatchProvider

    return VoxtralBatchProvider(**options)


BATCH_PROVIDERS: dict[str, Callable[..., BatchProvider]] = {
    "fake": FakeBatchProvider,
    "whisper-local": _whisper_local,
    "voxtral-batch": _voxtral_batch,
}

STREAMING_PROVIDERS: dict[str, Callable[..., StreamingProvider]] = {
    "fake-stream": FakeStreamingProvider,
}
