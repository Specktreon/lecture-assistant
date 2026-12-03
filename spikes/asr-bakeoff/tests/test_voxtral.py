import json
from pathlib import Path

import httpx
import pytest

from asr_bakeoff.audio import load_audio
from asr_bakeoff.providers.voxtral import VoxtralBatchProvider


def test_posts_multipart_and_parses_segments(tone_wav: Path) -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = request.content
        return httpx.Response(
            200,
            json={
                "model": "voxtral-mini-transcribe-3-0",
                "language": "fr",
                "text": "bonjour à tous",
                "segments": [
                    {"start": 0.0, "end": 1.2, "text": "bonjour"},
                    {"start": 1.2, "end": 2.0, "text": "à tous"},
                ],
            },
        )

    provider = VoxtralBatchProvider(
        api_key="test-key",
        base_url="https://api.eu.mistral.ai",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    transcript = provider.transcribe(load_audio(tone_wav), terms=["gradient"], language="fr")

    assert seen["url"] == "https://api.eu.mistral.ai/v1/audio/transcriptions"
    assert seen["auth"] == "Bearer test-key"
    body = seen["body"]
    assert isinstance(body, bytes)
    assert b'name="model"' in body
    assert b"voxtral-mini-transcribe-3-0" in body
    assert b'name="context_bias"' in body
    assert b"gradient" in body
    assert b"fLaC" in body  # audio sent as FLAC
    assert transcript.text == "bonjour à tous"
    assert transcript.language == "fr"


def test_api_error_is_raised(tone_wav: Path) -> None:
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(401, text=json.dumps({"message": "Unauthorized"}))
        )
    )
    provider = VoxtralBatchProvider(api_key="bad", client=client)

    with pytest.raises(RuntimeError, match="401"):
        provider.transcribe(load_audio(tone_wav), terms=[], language=None)


def test_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)

    with pytest.raises(SystemExit, match="MISTRAL_API_KEY"):
        VoxtralBatchProvider()
