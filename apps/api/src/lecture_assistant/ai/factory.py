"""Pick the AI implementations from settings."""

from lecture_assistant.ai.asr import StreamingASR
from lecture_assistant.ai.batch import BatchASR
from lecture_assistant.ai.llm import FakeLLM, LLMClient, OllamaLLM
from lecture_assistant.ai.replay import ReplayASR, ReplayBatchASR, load_script
from lecture_assistant.ai.translate import FakeTranslator, OllamaTranslator, Translator
from lecture_assistant.core.config import Settings


def build_streaming_asr(settings: Settings) -> StreamingASR:
    if settings.asr_provider == "whisper":
        from lecture_assistant.ai.whisper_local import WhisperStreamingASR  # noqa: PLC0415

        return WhisperStreamingASR(settings.whisper_model, settings.whisper_device)
    script = load_script(settings.asr_replay_script) if settings.asr_replay_script else None
    return ReplayASR(script)


def build_batch_asr(settings: Settings) -> BatchASR:
    """Same provider switch as live recognition (ADR 0022)."""
    if settings.asr_provider == "whisper":
        from lecture_assistant.ai.whisper_local import WhisperBatchASR  # noqa: PLC0415

        return WhisperBatchASR(settings.whisper_batch_model, settings.whisper_device)
    script = load_script(settings.asr_replay_script) if settings.asr_replay_script else None
    return ReplayBatchASR(script)


def build_translator(settings: Settings) -> Translator:
    """Local Ollama LLM, or the deterministic fake (ADR 0024)."""
    if settings.translator_provider == "ollama":
        return OllamaTranslator(
            settings.ollama_url,
            settings.ollama_model,
            timeout_seconds=settings.translate_timeout_seconds,
        )
    return FakeTranslator()


def build_llm(settings: Settings) -> LLMClient:
    """Local Ollama LLM for study materials, or the deterministic fake (ADR 0026)."""
    if settings.llm_provider == "ollama":
        return OllamaLLM(
            settings.ollama_url,
            settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
            context_tokens=settings.llm_context_tokens,
        )
    return FakeLLM()
