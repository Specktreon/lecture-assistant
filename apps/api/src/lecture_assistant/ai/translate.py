"""Translation interface (blueprint rule 7, ADR 0024).

Sentences are translated once per language and shared by every student. The default
engine is a local LLM served by Ollama (free, no API key); `FakeTranslator` is
deterministic for tests, CI and demos.
"""

from collections.abc import Sequence
from typing import Any, Protocol

import httpx

PROMPT_VERSION = "t1"

# Names the model understands better than BCP 47 codes.
LANGUAGE_NAMES = {
    "en": "English",
    "fr": "French",
    "ar": "Modern Standard Arabic",
    "zh-Hans": "Simplified Chinese",
}


class TranslationError(Exception):
    """The engine failed or answered something unusable. Never carries the text."""


class Translator(Protocol):
    name: str

    @property
    def model(self) -> str:
        """Model identifier stored on each translation unit."""
        ...

    async def translate(
        self, text: str, *, source: str, target: str, context: Sequence[str] = ()
    ) -> str:
        """Translate one sentence. `context` holds the preceding source sentences."""
        ...

    async def aclose(self) -> None: ...


def base_language(code: str) -> str:
    """`fr-FR` -> `fr`; `zh-Hans` stays (it names a script, not a region)."""
    return code if code.startswith("zh") else code.split("-", maxsplit=1)[0]


def same_language(a: str, b: str) -> bool:
    return base_language(a).lower() == base_language(b).lower()


class FakeTranslator:
    """Marks the text with the target language: `[ar] Bonjour.`. Deterministic."""

    name = "fake"

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[str, str, str, tuple[str, ...]]] = []

    @property
    def model(self) -> str:
        return "fake-translator"

    async def translate(
        self, text: str, *, source: str, target: str, context: Sequence[str] = ()
    ) -> str:
        self.calls.append((text, source, target, tuple(context)))
        if self.fail:
            raise TranslationError("fake-failure")
        return f"[{target}] {text}"

    async def aclose(self) -> None:
        return None


SYSTEM_PROMPT = (
    "You translate a university lecture transcript from {source} into {target}. "
    "Translate only the text after 'TRANSLATE:'. The context lines come just before it "
    "and are given for meaning only: do not translate or repeat them. Keep technical "
    "terms precise, and keep numbers, formulas, code and names unchanged. Answer with "
    "the translation only, without notes, quotes or explanations."
)


class OllamaTranslator:
    """A local LLM through Ollama's HTTP API (`/api/chat`). Free and offline."""

    name = "ollama"

    def __init__(
        self,
        base_url: str,
        model_name: str,
        *,
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.model_name = model_name
        self.client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"), timeout=timeout_seconds, transport=transport
        )

    @property
    def model(self) -> str:
        return f"ollama/{self.model_name}"

    async def translate(
        self, text: str, *, source: str, target: str, context: Sequence[str] = ()
    ) -> str:
        names = {
            "source": LANGUAGE_NAMES.get(base_language(source), source),
            "target": LANGUAGE_NAMES.get(target, LANGUAGE_NAMES.get(base_language(target), target)),
        }
        user = ""
        if context:
            user = "Context:\n" + "\n".join(context[-3:]) + "\n\n"
        user += f"TRANSLATE:\n{text}"
        body: dict[str, Any] = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT.format(**names)},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "keep_alive": "30m",
            "options": {"temperature": 0},
        }
        try:
            response = await self.client.post("/api/chat", json=body)
            response.raise_for_status()
            answer = response.json()["message"]["content"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise TranslationError(type(exc).__name__) from None
        return clean_answer(answer, text)

    async def aclose(self) -> None:
        await self.client.aclose()


QUOTES = {'"': '"', "'": "'", "«": "»", "“": "”", "「": "」"}


def clean_answer(answer: object, source_text: str) -> str:
    """Strip wrapping quotes and labels; reject empty or runaway answers."""
    if not isinstance(answer, str):
        raise TranslationError("not-text")
    cleaned = answer.strip()
    if cleaned.upper().startswith("TRANSLATE:"):
        cleaned = cleaned[len("TRANSLATE:") :].strip()
    closing = QUOTES.get(cleaned[:1])
    if closing and len(cleaned) > 1 and cleaned.endswith(closing):
        cleaned = cleaned[1:-1].strip()
    if not cleaned or len(cleaned) > 4 * len(source_text) + 200:
        raise TranslationError("bad-answer")
    return cleaned
