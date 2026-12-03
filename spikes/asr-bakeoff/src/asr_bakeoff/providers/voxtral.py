"""Mistral Voxtral batch transcription over HTTP.

Docs read 2026-12-03: POST /v1/audio/transcriptions with `model`, `file`, `language`,
`timestamp_granularities`, `context_bias`. Voxtral Mini Transcribe V2 is deprecated
(2026-10-31); the default is its replacement, Voxtral Mini Transcribe 3.
The realtime WebSocket protocol is not documented yet, so no streaming adapter exists.

Env: MISTRAL_API_KEY (required), MISTRAL_BASE_URL (default https://api.mistral.ai;
https://api.eu.mistral.ai for EU processing, +10% price, model availability varies).
"""

import io
import os
import time
from typing import Any

import av
import httpx

from asr_bakeoff.audio import Audio
from asr_bakeoff.providers.base import Segment, Transcript

DEFAULT_BATCH_MODEL = "voxtral-mini-transcribe-3-0"
DEFAULT_BASE_URL = "https://api.mistral.ai"


def encode_flac(audio: Audio) -> bytes:
    """Lossless and about half the size of WAV: matters for 2-hour uploads."""
    buffer = io.BytesIO()
    with av.open(buffer, mode="w", format="flac") as container:
        stream = container.add_stream("flac", rate=audio.sample_rate, layout="mono")
        frame = av.AudioFrame.from_ndarray(
            audio.samples.reshape(1, -1), format="s16", layout="mono"
        )
        frame.sample_rate = audio.sample_rate
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    return buffer.getvalue()


class VoxtralBatchProvider:
    name = "voxtral-batch"

    def __init__(
        self,
        model: str = DEFAULT_BATCH_MODEL,
        api_key: str | None = None,
        base_url: str | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        key = api_key or os.environ.get("MISTRAL_API_KEY")
        if not key:
            raise SystemExit("voxtral-batch needs MISTRAL_API_KEY in the environment")
        self.model = model
        self._client = client or httpx.Client(timeout=httpx.Timeout(600.0, connect=10.0))
        self._url = (base_url or os.environ.get("MISTRAL_BASE_URL") or DEFAULT_BASE_URL).rstrip(
            "/"
        ) + "/v1/audio/transcriptions"
        self._headers = {"Authorization": f"Bearer {key}"}

    def transcribe(self, audio: Audio, *, terms: list[str], language: str | None) -> Transcript:
        data: dict[str, Any] = {"model": self.model, "timestamp_granularities": ["segment"]}
        if language:
            data["language"] = language
        if terms:
            data["context_bias"] = terms
        started = time.perf_counter()
        response = self._client.post(
            self._url,
            headers=self._headers,
            data=data,
            files={"file": ("audio.flac", encode_flac(audio), "audio/flac")},
        )
        elapsed = time.perf_counter() - started
        if response.status_code >= 400:
            raise RuntimeError(f"Mistral API error {response.status_code}: {response.text[:300]}")
        body = response.json()
        segments = [
            Segment(float(s.get("start") or 0.0), float(s.get("end") or 0.0), s.get("text", ""))
            for s in body.get("segments") or []
        ]
        if not segments and body.get("text"):
            segments = [Segment(0.0, audio.duration_s, body["text"])]
        return Transcript(
            self.name,
            body.get("model", self.model),
            body.get("language"),
            segments,
            processing_s=elapsed,
        )
