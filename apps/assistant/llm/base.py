"""The LLM port.

AD-9: one port, provider by configuration. Everything above this module talks to
`LLMPort` and knows nothing about which provider is behind it - that is what
makes `LLM_BASE_URL` pointed at Ollama a configuration change rather than a code
change.

No provider SDK may be imported anywhere except apps/assistant/llm/. If you find
yourself importing `openai` in a view, a tool or a service, the port is being
bypassed.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


class LLMUnavailable(Exception):
    """The provider could not be reached, or refused the request.

    Never raised past the service layer: requirements 15.10 says an unavailable
    assistant must degrade gracefully while core blood search keeps working, so
    the service catches this and answers from the database instead.
    """


@dataclass(frozen=True)
class ToolCall:
    """A tool the model asked to run, with the arguments it supplied.

    The arguments are *untrusted input* - they came from a language model, which
    may hallucinate a blood group that does not exist or a city that is really
    an injection attempt. AD-7: validate every one before execution.
    """

    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Completion:
    """Either a tool call or a piece of text, never both in practice."""

    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()

    @property
    def wants_tool(self) -> bool:
        return bool(self.tool_calls)


class LLMPort(ABC):
    """What the assistant needs from a language model, and nothing more."""

    @abstractmethod
    def choose_tool(
        self, *, question: str, tools: list[dict[str, Any]], system: str
    ) -> Completion:
        """Classify the question and extract parameters for one of `tools`."""

    @abstractmethod
    def phrase_answer(self, *, question: str, grounding: str, system: str) -> str:
        """Turn supplied rows into a sentence. Adds no facts of its own."""

    @property
    def name(self) -> str:
        return type(self).__name__
