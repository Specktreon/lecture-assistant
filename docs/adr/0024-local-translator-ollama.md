# 0024. Translation through a local Ollama model

- Status: accepted
- Date: 2026-12-08

## Context

The blueprint recommends translating with Claude Haiku 5.5 (about $0.30 per lecture).
The project must run at zero cost for now, and tests and local development must need no
API key (rule 7). We need an LLM-based translator that keeps technical terms and handles
Arabic and Chinese, and that can be swapped for a hosted model later.

## Decision

- `ai/translate.py` defines the `Translator` protocol:
  `translate(text, *, source, target, context=()) -> str`, plus `name`, `model` and
  `aclose()`. Errors raise `TranslationError`; callers retry.
- `TRANSLATOR_PROVIDER=fake` (default) uses `FakeTranslator`, which returns
  `"[<target>] <text>"`. Tests, CI and the E2E journeys use it.
- `TRANSLATOR_PROVIDER=ollama` uses `OllamaTranslator`, which calls a local
  [Ollama](https://ollama.com) server's `/api/chat` over HTTP with httpx (already a
  dependency). Settings: `OLLAMA_URL`, `OLLAMA_MODEL` (default `qwen2.5:7b`) and
  `TRANSLATE_TIMEOUT_SECONDS`.
- The prompt is versioned (`PROMPT_VERSION`, stored on every translation unit). It
  gives the source and target language names, the last three sentences as context, and
  asks for the translation only. Requests use `temperature: 0`, `stream: false` and
  `keep_alive: 30m` so the model stays loaded during a lecture.
- `clean_answer` strips labels and wrapping quotes and rejects empty or runaway
  answers (longer than 4× the source plus 200 characters).
- The model id stored with each unit is `ollama/<model>`, so a later re-translation
  with another model can find what was produced by which.

## Consequences

- No cost and no data leaves the machine. Quality depends on the local model;
  `qwen2.5:7b` handles FR/EN/AR/ZH reasonably on an 8 GB GPU.
- Live Whisper and the Ollama model share video memory. On an 8 GB GPU, use a small
  Whisper model (or CPU) alongside a 7B translator, or a smaller translator model.
- Switching to Claude Haiku later means adding one `Translator` implementation and a
  provider value; nothing else changes.
