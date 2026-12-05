"""Pick the AI implementations from settings."""

from lecture_assistant.ai.asr import StreamingASR
from lecture_assistant.ai.replay import ReplayASR, load_script
from lecture_assistant.core.config import Settings


def build_streaming_asr(settings: Settings) -> StreamingASR:
    if settings.asr_provider == "whisper":
        from lecture_assistant.ai.whisper_local import WhisperStreamingASR  # noqa: PLC0415

        return WhisperStreamingASR(settings.whisper_model, settings.whisper_device)
    script = load_script(settings.asr_replay_script) if settings.asr_replay_script else None
    return ReplayASR(script)
