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
- It also rejects answers that contain a script neither language uses (for example
  Cyrillic inside Arabic, a real `qwen2.5:7b` failure on French-to-Arabic), a U+FFFD
  replacement character, or a non-Latin target answered without its script. Greedy
  decoding repeats a bad answer, so the client asks once more at temperature 0.4 before
  raising `TranslationError`. A rejected sentence becomes `translation.failed`, and
  students see the original with a note instead of garbled text.
- The model id stored with each unit is `ollama/<model>`, so a later re-translation
  with another model can find what was produced by which.

## Consequences

- No cost and no data leaves the machine. Quality depends on the local model. In a
  local check, `qwen2.5:7b` translated French into English and Chinese well, at about
  1 s per sentence once loaded. Arabic was mostly right but failed on some technical
  terms; those sentences fail visibly instead of showing garbled text. A stronger
  model, or a hosted one later, is a settings change.
- Live Whisper and the Ollama model share video memory. On an 8 GB GPU, use a small
  Whisper model (or CPU) alongside a 7B translator, or a smaller translator model.
- Switching to Claude Haiku later means adding one `Translator` implementation and a
  provider value; nothing else changes.
