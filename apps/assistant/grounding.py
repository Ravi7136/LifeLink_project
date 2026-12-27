"""Prompts, deterministic answers, and the checks on what the model says back.

Two rules do the heavy lifting here:

AD-10 - never trust that a request parameter was honoured. The rows that come
back are checked against the criteria they were fetched with, and the model's
sentence is checked against the rows. A model that invents a quantity has its
sentence discarded; it does not get to speak for the database.

AD-11 - every quantity is reported with its age, including in prose. The
grounding text and the template answer both carry it, so neither path can
produce "we have 12 units" with no "as of".
"""

from __future__ import annotations

import json
import re

from apps.assistant.tools.registry import ToolResult

SYSTEM_TOOL_CHOICE = """You route questions about a blood bank network to one tool.

Pick exactly one tool and extract its parameters from the question. Use the
blood group exactly as written, with a plain ASCII hyphen for negative groups
(O-, not O−). If the question is not about blood availability or blood bank
locations, call no tool at all.

Never answer the question yourself. You have no data; the tools do."""

SYSTEM_GROUNDED_ANSWER = """You answer using ONLY the records supplied to you.

Absolute rules:
- Use no fact that is not in the records. Invent no blood bank, quantity or city.
- Every quantity you mention must be reported with when it was last updated.
- These are quantities a blood bank RECORDED, not confirmed availability, and
  not a reservation. Never say blood is reserved, held, guaranteed or confirmed.
- Advise telephoning the blood bank to confirm before travelling.
- If a record is marked stale, say so plainly.
- Be brief: three sentences at most. No preamble, no markdown headings.

If the records are empty, say that nothing matching was recorded. Do not
speculate about what might be available elsewhere."""

# What the assistant says when the model is unreachable or has nothing to work
# with. Requirements 15.10: the fallback must be clear, and core search must
# stay usable.
NO_RECORDS_ANSWER = (
    "No blood bank has recorded stock matching that. A blank result means "
    "nothing was recorded, not that nothing is available - telephone blood "
    "banks directly, and try the availability search for a wider look."
)

PROVIDER_DOWN_NOTE = (
    "The AI assistant is unavailable, so this answer is read straight from the "
    "database instead."
)


def grounding_text(result: ToolResult) -> str:
    """The exact payload that crosses the network.

    Tier A only. Every field here is already public on the website, which is
    what makes sending it acceptable under AD-5. If you are tempted to add a
    requester name, a patient location or an email address, you are writing a
    Tier B feature and it does not belong in this function.
    """
    return json.dumps(result.rows, indent=2, sort_keys=True)


def rows_match_criteria(result: ToolResult) -> bool:
    """AD-10: did the query actually honour what was asked for?

    Cheap to check and it catches the real failure - a selector changed, a
    filter silently dropped - before a confident sentence is built on top of it.
    """
    group = result.criteria.get("blood_group")
    component = result.criteria.get("component")
    city = result.criteria.get("city")

    for row in result.rows:
        if group and row.get("blood_group") != group:
            return False
        if component and row.get("component") != component:
            return False
        if city and city.lower() not in str(row.get("city", "")).lower():
            return False
    return True


def _integers_in(text: str) -> set[int]:
    return {int(match) for match in re.findall(r"\d+", text)}


def answer_is_grounded(answer: str, result: ToolResult) -> bool:
    """Does the model's sentence contain a number it was never given?

    The allowed set is every integer in the records it was shown, plus the
    number of records and the number of distinct blood banks - counts it may
    legitimately compute. Any other number is a fact the model supplied itself,
    which is exactly what must not reach the user.
    """
    allowed = _integers_in(grounding_text(result))
    allowed.add(len(result.rows))
    allowed.add(len({row.get("blood_bank") for row in result.rows}))

    return _integers_in(answer) <= allowed


def template_answer(result: ToolResult) -> str:
    """A deterministic answer built from rows, with no model involved.

    Used when the provider is down, when the model's sentence fails grounding,
    and when there are no rows at all. It is plainer than the model's phrasing
    and it is always correct, which is the right trade for a demo.
    """
    if result.is_empty:
        return NO_RECORDS_ANSWER

    if result.tool == "list_blood_banks":
        lines = [
            f"{row['blood_bank']} in {row['city']}"
            + (f", telephone {row['telephone']}" if row.get("telephone") else "")
            for row in result.rows[:5]
        ]
        more = len(result.rows) - len(lines)
        text = "; ".join(lines) + "."
        if more > 0:
            text += f" {more} more are listed on the blood banks page."
        return text

    lines = []
    for row in result.rows[:5]:
        stale = " (this figure is stale)" if row.get("is_stale") else ""
        lines.append(
            f"{row['blood_bank']} in {row['city']} recorded "
            f"{row['recorded_units']} units of {row['blood_group']} "
            f"{row['component']} as of {row['last_updated_at']}{stale}"
        )
    more = len(result.rows) - len(lines)
    text = "; ".join(lines) + "."
    if more > 0:
        text += f" {more} further records matched."
    # AD-11, in the one path that does not go through the model's system prompt.
    text += (
        " These are recorded figures, not confirmed availability - telephone the "
        "blood bank before travelling."
    )
    return text
