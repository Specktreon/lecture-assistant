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
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT.format(**names)},
            {"role": "user", "content": user},
        ]
        # Greedy decoding repeats a bad answer exactly; the second try samples a little.
        for temperature in ANSWER_TEMPERATURES:
            body: dict[str, Any] = {
                "model": self.model_name,
                "messages": messages,
                "stream": False,
                "keep_alive": "30m",
                "options": {"temperature": temperature},
            }
            try:
                response = await self.client.post("/api/chat", json=body)
                response.raise_for_status()
                answer = response.json()["message"]["content"]
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                raise TranslationError(type(exc).__name__) from None
            try:
                return clean_answer(answer, text, source=source, target=target)
            except TranslationError:
                if temperature == ANSWER_TEMPERATURES[-1]:
                    raise
        raise TranslationError("bad-answer")  # pragma: no cover

    async def aclose(self) -> None:
        await self.client.aclose()


ANSWER_TEMPERATURES = (0.0, 0.4)

# Unicode blocks of the scripts a stray token most often comes from.
SCRIPT_RANGES = {
    "arabic": ((0x0600, 0x06FF), (0x0750, 0x077F), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF)),
    "han": ((0x4E00, 0x9FFF), (0x3400, 0x4DBF)),
    "kana": ((0x3040, 0x30FF),),
    "hangul": ((0xAC00, 0xD7AF), (0x1100, 0x11FF)),
    "cyrillic": ((0x0400, 0x052F),),
    "greek": ((0x0370, 0x03FF),),
    "hebrew": ((0x0590, 0x05FF),),
}
LANGUAGE_SCRIPTS = {
    "ar": {"arabic"},
    "fa": {"arabic"},
    "zh": {"han"},
    "ja": {"han", "kana"},
    "ko": {"hangul", "han"},
    "ru": {"cyrillic"},
    "uk": {"cyrillic"},
    "el": {"greek"},
    "he": {"hebrew"},
}


def script_of(char: str) -> str | None:
    point = ord(char)
    for script, ranges in SCRIPT_RANGES.items():
        if any(low <= point <= high for low, high in ranges):
            return script
    return None


def check_script(answer: str, source_text: str, *, source: str, target: str) -> None:
    """Reject answers with characters from a script neither language uses (a known
    small-model failure), and non-Latin targets answered without their script."""
    if "�" in answer:
        raise TranslationError("wrong-script")

    def scripts(code: str) -> set[str]:
        return LANGUAGE_SCRIPTS.get(code.split("-", maxsplit=1)[0].lower(), set())

    wanted = scripts(target)
    allowed = wanted | scripts(source)
    seen = {script for char in answer if (script := script_of(char))}
    if seen - allowed:
        raise TranslationError("wrong-script")
    if wanted and not seen & wanted and sum(c.isalpha() for c in source_text) >= 4:
        raise TranslationError("wrong-script")


QUOTES = {'"': '"', "'": "'", "«": "»", "“": "”", "「": "」"}


def clean_answer(answer: object, source_text: str, *, source: str = "", target: str = "") -> str:
    """Strip wrapping quotes and labels; reject empty, runaway or wrong-script answers."""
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
    check_script(cleaned, source_text, source=source, target=target)
    return cleaned
