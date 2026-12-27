"""The only module in LifeLink that imports a provider SDK.

It speaks the OpenAI chat-completions dialect, which Ollama, vLLM, Together,
Groq and OpenAI itself all serve. Switching provider is three environment
variables (AD-9); no other file changes.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from django.conf import settings

from apps.assistant.llm.base import Completion, LLMPort, LLMUnavailable, ToolCall

logger = logging.getLogger(__name__)

# A demo waits on this, so fail fast rather than hanging a page load. The
# fallback answer is built from the database and is always available.
REQUEST_TIMEOUT_SECONDS = 20.0
MAX_RETRIES = 1


class OpenAICompatibleLLM(LLMPort):
    def __init__(self, *, base_url=None, api_key=None, model=None):
        self.base_url = base_url or settings.LLM_BASE_URL
        self.api_key = api_key or settings.LLM_API_KEY
        self.model = model or settings.LLM_MODEL

        if not self.api_key:
            # Ollama and some local servers ignore the key but the SDK requires
            # one to be present, so send a placeholder rather than failing here.
            self.api_key = "not-needed"

        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover - dependency is pinned
            raise LLMUnavailable("The openai package is not installed.") from exc

        self._client = OpenAI(
            base_url=self.base_url,
            api_key=self.api_key,
            timeout=REQUEST_TIMEOUT_SECONDS,
            max_retries=MAX_RETRIES,
        )

    @property
    def name(self) -> str:
        return f"{self.model} at {self.base_url}"

    def _chat(self, **kwargs) -> Any:
        """One place to turn every provider failure into LLMUnavailable.

        Deliberately broad: a demo must survive a bad key, a rate limit, a DNS
        failure, a proxy, an unexpected response shape and a model that no
        longer exists, and it should behave identically for all of them.
        """
        try:
            return self._client.chat.completions.create(model=self.model, **kwargs)
        except Exception as exc:
            logger.warning("LLM provider call failed: %s: %s", type(exc).__name__, exc)
            raise LLMUnavailable(str(exc)) from exc

    def choose_tool(
        self, *, question: str, tools: list[dict[str, Any]], system: str
    ) -> Completion:
        response = self._chat(
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": question},
            ],
            tools=tools,
            tool_choice="auto",
            temperature=0,
        )

        try:
            message = response.choices[0].message
        except (AttributeError, IndexError, TypeError) as exc:
            raise LLMUnavailable("The provider returned no usable choice.") from exc

        calls: list[ToolCall] = []
        for call in getattr(message, "tool_calls", None) or []:
            try:
                arguments = json.loads(call.function.arguments or "{}")
            except (json.JSONDecodeError, AttributeError):
                # A model that emits unparseable arguments is treated as having
                # asked for nothing; the service then answers from the database.
                logger.warning("Unparseable tool arguments from the model.")
                continue
            if not isinstance(arguments, dict):
                continue
            calls.append(ToolCall(name=call.function.name, arguments=arguments))

        return Completion(text=message.content or "", tool_calls=tuple(calls))

    def phrase_answer(self, *, question: str, grounding: str, system: str) -> str:
        response = self._chat(
            messages=[
                {"role": "system", "content": system},
                {
                    "role": "user",
                    "content": f"Question: {question}\n\nRecords:\n{grounding}",
                },
            ],
            temperature=0,
        )
        try:
            return (response.choices[0].message.content or "").strip()
        except (AttributeError, IndexError, TypeError) as exc:
            raise LLMUnavailable("The provider returned no usable text.") from exc
