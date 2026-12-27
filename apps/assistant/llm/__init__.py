"""Provider selection. The rest of the app calls get_llm() and asks no questions."""

from __future__ import annotations

from django.conf import settings

from apps.assistant.llm.base import Completion, LLMPort, LLMUnavailable, ToolCall

__all__ = ["Completion", "LLMPort", "LLMUnavailable", "ToolCall", "get_llm"]

# Tests install a fake here rather than monkeypatching imports (AD-21).
_override: LLMPort | None = None


def set_llm_override(port: LLMPort | None) -> None:
    global _override
    _override = port


def get_llm() -> LLMPort:
    if _override is not None:
        return _override

    from apps.assistant.llm.openai_compatible import OpenAICompatibleLLM

    return OpenAICompatibleLLM()


def provider_is_configured() -> bool:
    """Whether a key is present. Used only to word the fallback message
    helpfully - the assistant degrades the same way either way."""
    return bool(settings.LLM_API_KEY) or "localhost" in settings.LLM_BASE_URL
