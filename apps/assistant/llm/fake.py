"""Test doubles for the LLM port.

AD-21: the provider is faked in tests. Tests must never reach a network - they
would be slow, flaky, cost money, and they could not reproduce the failure modes
that matter (a hallucinated quantity, an invented blood group, a dead provider).
"""

from __future__ import annotations

from typing import Any

from apps.assistant.llm.base import Completion, LLMPort, LLMUnavailable, ToolCall


class FakeLLM(LLMPort):
    """Returns whatever the test told it to, and records what it was asked.

    `seen_grounding` and `seen_questions` are what the two-tier tests assert on:
    they are the exact payloads that would have crossed the network, so a test
    can prove a private value never did (AD-5).
    """

    def __init__(
        self,
        *,
        tool_call: ToolCall | None = None,
        answer: str = "A grounded answer.",
        fail_on_choose: bool = False,
        fail_on_phrase: bool = False,
    ):
        self.tool_call = tool_call
        self.answer = answer
        self.fail_on_choose = fail_on_choose
        self.fail_on_phrase = fail_on_phrase

        self.seen_questions: list[str] = []
        self.seen_grounding: list[str] = []
        self.seen_tools: list[list[dict[str, Any]]] = []
        self.choose_calls = 0
        self.phrase_calls = 0

    @property
    def name(self) -> str:
        return "FakeLLM"

    def choose_tool(
        self, *, question: str, tools: list[dict[str, Any]], system: str
    ) -> Completion:
        self.choose_calls += 1
        self.seen_questions.append(question)
        self.seen_tools.append(tools)
        if self.fail_on_choose:
            raise LLMUnavailable("Fake provider is down.")
        if self.tool_call is None:
            return Completion(text="")
        return Completion(tool_calls=(self.tool_call,))

    def phrase_answer(self, *, question: str, grounding: str, system: str) -> str:
        self.phrase_calls += 1
        self.seen_questions.append(question)
        self.seen_grounding.append(grounding)
        if self.fail_on_phrase:
            raise LLMUnavailable("Fake provider is down.")
        return self.answer

    @property
    def everything_sent(self) -> str:
        """Every byte this fake was given, for "was X ever sent?" assertions."""
        return "\n".join(self.seen_questions + self.seen_grounding)


class DeadLLM(LLMPort):
    """A provider that is never reachable. For graceful-degradation tests."""

    def choose_tool(self, **kwargs) -> Completion:
        raise LLMUnavailable("No provider configured.")

    def phrase_answer(self, **kwargs) -> str:
        raise LLMUnavailable("No provider configured.")
