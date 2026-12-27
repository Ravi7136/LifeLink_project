"""Provider conformance check.

Answers the one question that matters before a demo: does the configured
provider actually do the two things the assistant needs - pick a tool with
sensible arguments, and phrase an answer without inventing numbers?

Makes real network calls, so it is a command you run deliberately, never part
of the test suite (AD-21: tests use the fake).

    python manage.py check_llm
    LLM_BASE_URL=http://localhost:11434/v1 python manage.py check_llm
"""

from django.core.management.base import BaseCommand

from apps.assistant.grounding import (
    SYSTEM_GROUNDED_ANSWER,
    SYSTEM_TOOL_CHOICE,
    answer_is_grounded,
    grounding_text,
)
from apps.assistant.llm import LLMUnavailable, get_llm
from apps.assistant.tools.registry import TIER_A_TOOLS, ToolResult, validate_arguments

QUESTION = "Which blood banks have recorded O- packed red cells in Hyderabad?"

# A fixed set of rows, so the grounding verdict means the same thing on every
# run regardless of what is in the database.
SAMPLE = ToolResult(
    tool="search_blood_availability",
    criteria={"blood_group": "O-", "city": "Hyderabad"},
    rows=[
        {
            "blood_bank": "City Central Blood Bank",
            "city": "Hyderabad",
            "blood_group": "O-",
            "component": "Packed Red Cells",
            "recorded_units": 12,
            "last_updated_at": "2026-11-29T09:30",
            "is_stale": False,
            "telephone": "+91 40 1234 5678",
        }
    ],
)


class Command(BaseCommand):
    help = "Check that the configured LLM provider can do what the assistant needs."

    def handle(self, *args, **options):
        try:
            llm = get_llm()
        except LLMUnavailable as exc:
            self.stderr.write(self.style.ERROR(f"Provider unavailable: {exc}"))
            return

        self.stdout.write(f"Provider: {llm.name}")

        ok = True
        ok &= self._check_tool_choice(llm)
        ok &= self._check_grounding(llm)

        if ok:
            self.stdout.write(self.style.SUCCESS("Provider conforms."))
        else:
            self.stdout.write(
                self.style.WARNING(
                    "Provider does not fully conform. The assistant will still "
                    "answer - it falls back to database answers - but the "
                    "phrasing will be plainer."
                )
            )

    def _check_tool_choice(self, llm) -> bool:
        self.stdout.write("\n1. Tool choice and parameter extraction")
        try:
            completion = llm.choose_tool(
                question=QUESTION, tools=TIER_A_TOOLS, system=SYSTEM_TOOL_CHOICE
            )
        except LLMUnavailable as exc:
            self.stderr.write(self.style.ERROR(f"   failed: {exc}"))
            return False

        if not completion.wants_tool:
            self.stderr.write(self.style.ERROR("   no tool chosen (tool calling may be unsupported)"))
            return False

        call = completion.tool_calls[0]
        self.stdout.write(f"   chose {call.name} with {call.arguments}")

        try:
            cleaned = validate_arguments(call.name, call.arguments)
        except Exception as exc:
            self.stderr.write(self.style.ERROR(f"   arguments rejected by validation: {exc}"))
            return False

        self.stdout.write(f"   validated to {cleaned}")
        if cleaned.get("blood_group") != "O-":
            self.stdout.write(
                self.style.WARNING("   did not extract O- (weaker models often miss this)")
            )
            return False
        return True

    def _check_grounding(self, llm) -> bool:
        self.stdout.write("\n2. Grounded phrasing")
        try:
            text = llm.phrase_answer(
                question=QUESTION,
                grounding=grounding_text(SAMPLE),
                system=SYSTEM_GROUNDED_ANSWER,
            )
        except LLMUnavailable as exc:
            self.stderr.write(self.style.ERROR(f"   failed: {exc}"))
            return False

        self.stdout.write(f"   said: {text}")

        if not answer_is_grounded(text, SAMPLE):
            self.stderr.write(
                self.style.ERROR("   contains a number it was not given - would be rejected")
            )
            return False

        self.stdout.write("   grounded: every number traces to the records supplied")

        forbidden = [w for w in ("reserved", "guaranteed", "confirmed availability") if w in text.lower()]
        if forbidden:
            self.stdout.write(
                self.style.WARNING(f"   wording to watch: said {forbidden} despite the prompt")
            )
        return True
