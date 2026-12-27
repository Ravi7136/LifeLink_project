"""The assistant's one entry point.

This is the flow in the architecture spine's sequence diagram, in order:

    question -> model classifies and extracts parameters (no private data sent)
             -> every parameter validated           (AD-7)
             -> parameterized query via a selector  (AD-6)
             -> zero rows? canned answer, model never sees it   (AD-8)
             -> rows checked against the criteria asked for     (AD-10)
             -> model phrases the answer from those rows only   (AD-5 Tier A)
             -> sentence checked for numbers it was never given (AD-10)
             -> answer carries the age of every figure          (AD-11)

Every failure at any step lands on `template_answer`, which is built from the
database and always available (requirements 15.10).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from apps.assistant.grounding import (
    NO_RECORDS_ANSWER,
    PROVIDER_DOWN_NOTE,
    SYSTEM_GROUNDED_ANSWER,
    SYSTEM_TOOL_CHOICE,
    answer_is_grounded,
    grounding_text,
    rows_match_criteria,
    template_answer,
)
from apps.assistant.llm import LLMUnavailable, get_llm
from apps.assistant.tools.private import PrivateResult, detect_tier_b, my_requests
from apps.assistant.tools.registry import (
    TIER_A_TOOLS,
    InvalidToolArguments,
    ToolResult,
    run_tool,
)

logger = logging.getLogger(__name__)

MAX_QUESTION_LENGTH = 500

OFF_TOPIC_ANSWER = (
    "I can answer questions about recorded blood availability and about blood "
    "banks on the network. Try asking which blood banks have recorded O- in "
    "Hyderabad."
)

SIGN_IN_ANSWER = (
    "That looks like a question about your own requests. Sign in and ask again - "
    "your requests are never sent to a language model, so I can only answer that "
    "one for you once I know who you are."
)

TIER_B_INTRO = "Here is what your own records say. This was read from the database and shown to you directly - no language model was involved."

TIER_B_EMPTY = (
    "You have no requests on record. Nothing was sent to a language model to "
    "establish that."
)

TIER_B_NOT_FOUND = (
    "I cannot find a request by that reference among your own records. Check the "
    "reference, or see all your requests on the requests page."
)


@dataclass
class Answer:
    """What the page renders. `notes` are shown to the user; `trace` is for the
    report and for tests, and explains why this answer took the path it did.

    `rows` is Tier A: public dicts, already sent to a provider.
    `private` is Tier B: ORM objects for a template, never serialised, never
    sent anywhere. The two are separate fields so that no code path can confuse
    one for the other (AD-5).
    """

    text: str
    tier: str = "A"
    rows: list[dict] = field(default_factory=list)
    private: PrivateResult | None = None
    notes: list[str] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)
    used_model: bool = False

    def note(self, message: str) -> None:
        self.notes.append(message)

    def step(self, message: str) -> None:
        self.trace.append(message)


def answer_question(question: str, user=None) -> Answer:
    """Answer a question, routing it to the tier its data belongs to (AD-5).

    Tier B is checked first and handled entirely locally, so a question about
    someone's own request never reaches a provider - not the record, and not the
    question text either. Only Tier A questions, whose data is already public on
    the website, go anywhere near a model.
    """
    question = (question or "").strip()[:MAX_QUESTION_LENGTH]
    answer = Answer(text="")

    if not question:
        answer.text = OFF_TOPIC_ANSWER
        answer.step("empty question")
        return answer

    # --- Tier B, before any provider call -------------------------------
    private_criteria = detect_tier_b(question)
    if private_criteria is not None:
        return _answer_tier_b(question, user, private_criteria, answer)

    llm = get_llm()

    # 1. Classify and extract. The question is the only thing sent here, and it
    #    is the user's own words - no database content accompanies it.
    try:
        completion = llm.choose_tool(
            question=question, tools=TIER_A_TOOLS, system=SYSTEM_TOOL_CHOICE
        )
        answer.step(f"tool choice via {llm.name}")
    except LLMUnavailable as exc:
        logger.info("Assistant falling back, provider unavailable: %s", exc)
        return _answer_without_model(question, answer)

    if not completion.wants_tool:
        answer.text = OFF_TOPIC_ANSWER
        answer.step("model chose no tool")
        return answer

    call = completion.tool_calls[0]
    answer.step(f"tool {call.name} with {call.arguments}")

    # 2. Validate, then query. A rejected argument never reaches a queryset.
    try:
        result = run_tool(call.name, call.arguments)
    except InvalidToolArguments as exc:
        answer.text = (
            f"I could not use that: {exc}. Try naming a blood group such as O- "
            "and a city."
        )
        answer.step(f"arguments refused: {exc}")
        return answer

    answer.rows = result.rows

    # 3. AD-8: an empty result never reaches the model. There is nothing for it
    #    to ground on, so anything it said would be invention.
    if result.is_empty:
        answer.text = NO_RECORDS_ANSWER
        answer.step("no rows; model not consulted (AD-8)")
        return answer

    # 4. AD-10: did the query honour what was asked?
    if not rows_match_criteria(result):
        answer.text = template_answer(result)
        answer.note(
            "Some records did not match the filters requested, so this answer "
            "is read directly from the database."
        )
        answer.step("criteria mismatch; template answer used (AD-10)")
        return answer

    # 5. Tier A grounding: public rows go to the provider with a strict prompt.
    try:
        phrased = llm.phrase_answer(
            question=question,
            grounding=grounding_text(result),
            system=SYSTEM_GROUNDED_ANSWER,
        )
        answer.used_model = True
    except LLMUnavailable as exc:
        logger.info("Assistant falling back during phrasing: %s", exc)
        answer.text = template_answer(result)
        answer.note(PROVIDER_DOWN_NOTE)
        answer.step(f"phrasing unavailable: {exc}")
        return answer

    # 6. AD-10 again, on the way out: a sentence containing a number the model
    #    was never given is discarded rather than shown.
    if not phrased or not answer_is_grounded(phrased, result):
        answer.text = template_answer(result)
        answer.note(
            "The assistant's wording did not match the records, so this answer "
            "is read directly from the database."
        )
        answer.step("ungrounded phrasing rejected (AD-10)")
        answer.used_model = False
        return answer

    answer.text = phrased
    answer.step("grounded answer from model")
    return answer


def _answer_tier_b(question: str, user, criteria: dict, answer: Answer) -> Answer:
    """Answer from the asker's own records, with no provider involved at all.

    Nothing in this function calls `get_llm()`. That is the point, and there is
    a test asserting the provider is never touched on this path.
    """
    answer.tier = "B"
    answer.step("tier B detected locally; no provider call")

    if user is None or not user.is_authenticated:
        answer.text = SIGN_IN_ANSWER
        answer.step("anonymous; nothing read")
        return answer

    result = my_requests(user, reference=criteria.get("reference", ""))
    answer.private = result

    if result.reference_not_found:
        # Says the same thing whether the reference is unknown or simply not
        # theirs. Distinguishing the two would confirm other people's
        # references exist.
        answer.text = TIER_B_NOT_FOUND
        answer.step("reference not within this user's records")
        return answer

    if result.is_empty:
        answer.text = TIER_B_EMPTY
        answer.step("no records for this user")
        return answer

    answer.text = TIER_B_INTRO
    answer.step(f"rendered {len(result.requests)} private record(s) from templates")
    return answer


def _answer_without_model(question: str, answer: Answer) -> Answer:
    """No provider, so no classification. Answer from the database anyway.

    This is the demo's insurance policy (requirements 15.10). The question is
    read for a blood group and a city with a plain regular expression - crude
    next to a model, and completely offline.
    """
    from apps.assistant.tools.fallback import intent_from_text

    tool_name, arguments = intent_from_text(question)
    answer.note(PROVIDER_DOWN_NOTE)
    answer.step("no provider; regex intent used")

    try:
        result = run_tool(tool_name, arguments)
    except InvalidToolArguments as exc:
        answer.text = NO_RECORDS_ANSWER
        answer.step(f"fallback arguments refused: {exc}")
        return answer

    answer.rows = result.rows
    answer.text = template_answer(result)
    answer.step(f"fallback {tool_name} with {arguments}")
    return answer


def answer_for_result(result: ToolResult) -> str:
    """Exposed for tests and for the report's worked examples."""
    return template_answer(result)
