"""Offline intent extraction, for when no model is reachable.

Deliberately crude: a few regular expressions over the question. It exists so a
demo with no internet still answers from the database rather than apologising
(requirements 15.10), and so the assistant is never the single point of failure
for the whole feature.

It produces the same (tool_name, arguments) shape the model produces, so the
arguments still go through the same validation (AD-7) - this module is not a
side door into the query layer.
"""

from __future__ import annotations

import re

from apps.catalog.models import BloodComponent

# Longest first, so "AB-" is matched before "B-" and "A+" before "A".
GROUP_PATTERN = re.compile(
    r"\b(AB[+\-−]|A[+\-−]|B[+\-−]|O[+\-−])",
    re.IGNORECASE,
)

CITY_PATTERN = re.compile(
    r"\b(?:in|at|near|around)\s+([A-Z][A-Za-z.\-']+(?:\s+[A-Z][A-Za-z.\-']+)?)"
)

BANK_WORDS = re.compile(
    r"\b(where|which blood banks?|list|contact|phone|telephone|address|near)\b",
    re.IGNORECASE,
)

AVAILABILITY_WORDS = re.compile(
    r"\b(availab\w*|stock|units?|have|held|holding|supply)\b", re.IGNORECASE
)


def intent_from_text(question: str) -> tuple[str, dict]:
    """Guess a tool and arguments from the question's plain text."""
    arguments: dict[str, str] = {}

    group = GROUP_PATTERN.search(question)
    if group:
        arguments["blood_group"] = group.group(1).upper().replace("−", "-")

    city = CITY_PATTERN.search(question)
    if city:
        arguments["city"] = city.group(1).strip()

    for component in BloodComponent.objects.values_list("name", flat=True):
        if component.lower() in question.lower():
            arguments["component"] = component
            break

    # A question naming a blood group is about availability even if it also says
    # "where" - the group is the stronger signal.
    wants_banks = BANK_WORDS.search(question) and not group
    if wants_banks and not AVAILABILITY_WORDS.search(question):
        return "list_blood_banks", {k: v for k, v in arguments.items() if k == "city"}

    return "search_blood_availability", arguments
