"""Language model interface for study materials (blueprint rule 7, ADR 0026).

Generation asks for JSON that matches a schema. `OllamaLLM` uses a local model through
Ollama's structured outputs (free, no API key); `FakeLLM` answers every task
deterministically from the numbered transcript lines in the prompt, so tests, CI and
demos need no model.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import httpx

Task = Literal["outline", "section", "summary", "flashcards", "verify"]


class LLMError(Exception):
    """The model failed or answered something unusable. Never carries lecture text."""


@dataclass
class Usage:
    """Token counts reported by the engine, summed over a generation run."""

    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, other: "Usage") -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens


class LLMClient(Protocol):
    name: str

    @property
    def model(self) -> str:
        """Model identifier stored on each generation run."""
        ...

    async def complete_json(
        self, task: Task, *, system: str, user: str, schema: dict[str, Any]
    ) -> tuple[Any, Usage]:
        """One structured answer for `task`, parsed from JSON, and its token usage."""
        ...

    async def aclose(self) -> None: ...


# --- Fake ------------------------------------------------------------------------------

LINE = re.compile(r"^\[S(\d+) (\d+:\d{2}(?::\d{2})?)\] (.*)$", re.MULTILINE)
ITEM = re.compile(r"^\[(?P<id>[A-Za-z0-9_-]+)\] (?P<text>.*?) \(sources: (?P<src>[\d, ]*)\)$", re.M)


@dataclass
class FakeLLM:
    """Deterministic answers built from the prompt's `[S0001 00:12] text` lines.

    - outline: one section per `section_size` lines, titled after its first line;
    - section: one key-point block per line, citing it;
    - summary: the first block of each section;
    - flashcards: one card per line, at most two per section;
    - verify: `supported`, or `unsupported` for any item containing `unsupported_marker`.
    """

    section_size: int = 4
    unsupported_marker: str = "UNSUPPORTED"
    fail: bool = False
    calls: list[Task] = field(default_factory=list)
    name: str = "fake"

    @property
    def model(self) -> str:
        return "fake-llm"

    async def complete_json(
        self, task: Task, *, system: str, user: str, schema: dict[str, Any]
    ) -> tuple[Any, Usage]:
        self.calls.append(task)
        if self.fail:
            raise LLMError("fake-failure")
        lines = [(int(seq), text) for seq, _time, text in LINE.findall(user)]
        usage = Usage(input_tokens=len(user) // 4, output_tokens=10)
        if task == "outline":
            sections = [
                {
                    "title": f"Part {index + 1}: {lines[start][1][:40]}",
                    "seq_from": lines[start][0],
                    "seq_to": lines[min(start + self.section_size, len(lines)) - 1][0],
                }
                for index, start in enumerate(range(0, len(lines), self.section_size))
            ]
            return {"sections": sections}, usage
        if task == "section":
            blocks = [
                {"kind": "key_point", "text": text, "sources": [seq], "uncertain": False}
                for seq, text in lines
            ]
            return {"blocks": blocks}, usage
        if task == "flashcards":
            cards = [
                {"question": f"What was said about: {text[:30]}?", "answer": text, "sources": [seq]}
                for seq, text in lines[:2]
            ]
            return {"cards": cards}, usage
        if task == "summary":
            points = [
                {"text": match["text"], "sources": _numbers(match["src"])}
                for match in ITEM.finditer(user)
            ]
            return {"points": points[:5]}, usage
        verdicts = [
            {
                "id": match["id"],
                "verdict": "unsupported"
                if self.unsupported_marker in match["text"]
                else "supported",
                "reason": "Not said in the cited lines."
                if self.unsupported_marker in match["text"]
                else "",
            }
            for match in ITEM.finditer(user)
        ]
        return {"verdicts": verdicts}, usage

    async def aclose(self) -> None:
        return None


def _numbers(text: str) -> list[int]:
    return [int(part) for part in re.findall(r"\d+", text)]


# --- Ollama ----------------------------------------------------------------------------


class OllamaLLM:
    """A local model through Ollama's `/api/chat` with a JSON schema `format`."""

    name = "ollama"

    def __init__(
        self,
        base_url: str,
        model_name: str,
        *,
        timeout_seconds: float = 300.0,
        context_tokens: int = 16384,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.model_name = model_name
        self.context_tokens = context_tokens
        self.client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"), timeout=timeout_seconds, transport=transport
        )

    @property
    def model(self) -> str:
        return f"ollama/{self.model_name}"

    async def complete_json(
        self, task: Task, *, system: str, user: str, schema: dict[str, Any]
    ) -> tuple[Any, Usage]:
        body: dict[str, Any] = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "format": schema,
            "stream": False,
            "keep_alive": "30m",
            "options": {"temperature": 0, "num_ctx": self.context_tokens},
        }
        try:
            response = await self.client.post("/api/chat", json=body)
            response.raise_for_status()
            payload = response.json()
            content = payload["message"]["content"]
            answer = json.loads(content)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise LLMError(type(exc).__name__) from None
        usage = Usage(
            input_tokens=int(payload.get("prompt_eval_count") or 0),
            output_tokens=int(payload.get("eval_count") or 0),
        )
        return answer, usage

    async def aclose(self) -> None:
        await self.client.aclose()
