"""Translator adapters (ADR 0024): the fake and the local Ollama client."""

import json
from typing import cast

import httpx
import pytest

from lecture_assistant.ai.factory import build_translator
from lecture_assistant.ai.translate import (
    FakeTranslator,
    OllamaTranslator,
    TranslationError,
    base_language,
    clean_answer,
    same_language,
)
from tests.conftest import make_settings


async def test_fake_marks_the_target_and_records_calls() -> None:
    fake = FakeTranslator()
    assert await fake.translate("Bonjour.", source="fr", target="ar", context=["x"]) == (
        "[ar] Bonjour."
    )
    assert fake.calls == [("Bonjour.", "fr", "ar", ("x",))]
    with pytest.raises(TranslationError):
        await FakeTranslator(fail=True).translate("a", source="fr", target="en")


def test_language_codes_compare_by_base_language() -> None:
    assert base_language("fr-FR") == "fr"
    assert base_language("zh-Hans") == "zh-Hans"
    assert same_language("fr", "fr-CA")
    assert not same_language("fr", "en")


async def test_ollama_sends_one_chat_request_with_context() -> None:
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": " « Hello everyone. » "}})

    translator = OllamaTranslator(
        "http://ollama.test/", "qwen2.5:7b", transport=httpx.MockTransport(handler)
    )
    try:
        text = await translator.translate(
            "Bonjour à tous.", source="fr-FR", target="en", context=["a", "b", "c", "d"]
        )
    finally:
        await translator.aclose()

    assert text == "Hello everyone."
    assert translator.model == "ollama/qwen2.5:7b"
    (body,) = seen
    assert body["model"] == "qwen2.5:7b"
    assert body["stream"] is False
    assert body["options"] == {"temperature": 0}
    messages = cast("list[dict[str, str]]", body["messages"])
    system, user = messages
    assert "from French into English" in system["content"]
    assert user["content"] == "Context:\nb\nc\nd\n\nTRANSLATE:\nBonjour à tous."


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, json={"message": {}}),
        httpx.Response(200, json={"message": {"content": "   "}}),
    ],
)
async def test_ollama_failures_become_translation_errors(response: httpx.Response) -> None:
    translator = OllamaTranslator(
        "http://ollama.test", "m", transport=httpx.MockTransport(lambda _r: response)
    )
    try:
        with pytest.raises(TranslationError) as raised:
            await translator.translate("Secret lecture text.", source="fr", target="en")
    finally:
        await translator.aclose()
    assert "Secret" not in str(raised.value)


def test_runaway_answers_are_rejected() -> None:
    assert clean_answer("TRANSLATE: Hi.", "Salut.") == "Hi."
    with pytest.raises(TranslationError):
        clean_answer("x" * 500, "court")
    with pytest.raises(TranslationError):
        clean_answer(None, "court")


async def test_factory_switches_on_the_provider() -> None:
    assert isinstance(build_translator(make_settings()), FakeTranslator)
    ollama = build_translator(make_settings(translator_provider="ollama"))
    assert isinstance(ollama, OllamaTranslator)
    await ollama.aclose()
