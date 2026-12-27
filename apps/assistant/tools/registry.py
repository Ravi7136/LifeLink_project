"""The fixed tool set the assistant may run.

AD-6: the model never authors SQL. It picks a name from this registry and
supplies arguments; the query itself is written here, in Python, against the
same selectors the public pages use.

AD-7: every model-supplied parameter is validated before execution. The
arguments arriving here came from a language model - treat them exactly as you
would a query string typed by a stranger. A value that does not match reference
data is rejected, never coerced into a query and hoped for.

Day 7 ships Tier A only: every tool here returns public data, so its rows may
cross the network to a model provider (AD-5). Tier B tools answer from private
records and are rendered by templates instead - they arrive on day 8 and must
never be added to this registry's Tier A section.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from apps.catalog.models import BloodComponent, BloodGroup
from apps.inventory.selectors import search_availability
from apps.organizations.views import public_blood_banks

MAX_CITY_LENGTH = 100
MAX_ROWS = 25

# A city name a person could actually type. Anything else is a model mistake or
# an attempt at something else, and is rejected rather than cleaned up.
CITY_PATTERN = re.compile(r"^[A-Za-z][A-Za-z .'\-]{0,99}$")

# AD-19: models readily emit the typographic minus for a negative blood group.
# It is normalised to the ASCII hyphen-minus here, once, at the boundary.
TYPOGRAPHIC_MINUS = "−"
EN_DASH = "–"


class InvalidToolArguments(ValueError):
    """The model supplied arguments that do not match reference data."""


@dataclass(frozen=True)
class ToolResult:
    """Rows plus the criteria they were actually fetched with.

    AD-10 depends on `criteria`: never trust that a requested parameter was
    honoured. The caller compares what was asked for against what came back,
    rather than assuming the two agree.
    """

    tool: str
    criteria: dict[str, Any]
    rows: list[dict[str, Any]]

    @property
    def is_empty(self) -> bool:
        return not self.rows


TIER_A_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_blood_availability",
            "description": (
                "Find what blood banks have recorded as held. Returns recorded "
                "quantities with the time each was last updated. Use for "
                "questions about whether blood is available anywhere."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "blood_group": {
                        "type": "string",
                        "description": "Blood group such as O+, O-, AB+. Omit for any.",
                    },
                    "component": {
                        "type": "string",
                        "description": (
                            "Component such as Packed Red Cells, Platelets, "
                            "Whole Blood. Omit for any."
                        ),
                    },
                    "city": {
                        "type": "string",
                        "description": "City to restrict the search to. Omit for all cities.",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_blood_banks",
            "description": (
                "List verified blood banks with their city and telephone number. "
                "Use for questions about where blood banks are or how to contact them."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "City to restrict the list to. Omit for all cities.",
                    },
                },
                "required": [],
            },
        },
    },
]

TIER_A_TOOL_NAMES = {t["function"]["name"] for t in TIER_A_TOOLS}


# --------------------------------------------------------------------------
# Validation (AD-7)
# --------------------------------------------------------------------------


def _clean_blood_group(value: Any) -> str:
    if value in (None, ""):
        return ""
    if not isinstance(value, str):
        raise InvalidToolArguments("blood_group must be text.")
    candidate = (
        value.strip()
        .upper()
        .replace(TYPOGRAPHIC_MINUS, "-")
        .replace(EN_DASH, "-")
        .replace(" ", "")
    )
    # Checked against reference data, not a regex: the eight codes in the
    # database are the only acceptable answers.
    if not BloodGroup.objects.filter(code=candidate).exists():
        raise InvalidToolArguments(f"{value!r} is not a blood group on record.")
    return candidate


def _clean_component(value: Any) -> str:
    if value in (None, ""):
        return ""
    if not isinstance(value, str):
        raise InvalidToolArguments("component must be text.")
    candidate = value.strip()
    exact = BloodComponent.objects.filter(name__iexact=candidate).first()
    if exact is not None:
        return exact.name
    # Models shorten names ("platelet", "red cells"). One narrow, unambiguous
    # match is accepted; anything ambiguous is refused rather than guessed.
    matches = list(BloodComponent.objects.filter(name__icontains=candidate)[:2])
    if len(matches) == 1:
        return matches[0].name
    raise InvalidToolArguments(f"{value!r} is not a blood component on record.")


def _clean_city(value: Any) -> str:
    if value in (None, ""):
        return ""
    if not isinstance(value, str):
        raise InvalidToolArguments("city must be text.")
    candidate = value.strip()[:MAX_CITY_LENGTH]
    if not CITY_PATTERN.match(candidate):
        raise InvalidToolArguments(f"{value!r} is not a usable city name.")
    return candidate


CLEANERS = {
    "blood_group": _clean_blood_group,
    "component": _clean_component,
    "city": _clean_city,
}


def validate_arguments(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Return cleaned arguments, or raise. Unknown keys are dropped, not passed.

    Dropping unknown keys matters: a model that invents `limit` or `organization_id`
    must not have it reach a queryset, where it could widen the query beyond
    what this tool is allowed to return.
    """
    if tool_name not in TIER_A_TOOL_NAMES:
        raise InvalidToolArguments(f"{tool_name!r} is not a tool the assistant has.")
    if not isinstance(arguments, dict):
        raise InvalidToolArguments("Tool arguments must be an object.")

    allowed = set(
        next(
            t["function"]["parameters"]["properties"]
            for t in TIER_A_TOOLS
            if t["function"]["name"] == tool_name
        )
    )

    cleaned: dict[str, Any] = {}
    for key, raw in arguments.items():
        if key not in allowed:
            continue
        cleaned[key] = CLEANERS[key](raw)
    return {k: v for k, v in cleaned.items() if v != ""}


# --------------------------------------------------------------------------
# Execution
# --------------------------------------------------------------------------


def _availability_rows(criteria: dict[str, Any]) -> list[dict[str, Any]]:
    records = search_availability(**criteria)[:MAX_ROWS]
    return [
        {
            "blood_bank": record.organization.name,
            "city": record.organization.city,
            "blood_group": record.blood_group.code,
            "component": record.component.name,
            "recorded_units": record.recorded_quantity,
            # AD-11: the age travels with the quantity. A row of this shape
            # cannot be rendered without its timestamp by accident.
            "last_updated_at": record.last_updated_at.isoformat(timespec="minutes"),
            "is_stale": record.is_stale,
            "telephone": record.organization.contact_number,
        }
        for record in records
    ]


def _blood_bank_rows(criteria: dict[str, Any]) -> list[dict[str, Any]]:
    banks = public_blood_banks()
    if criteria.get("city"):
        banks = banks.filter(city__icontains=criteria["city"])
    return [
        {
            "blood_bank": bank.name,
            "city": bank.city,
            "address": bank.address,
            "telephone": bank.contact_number,
        }
        for bank in banks[:MAX_ROWS]
    ]


RUNNERS = {
    "search_blood_availability": _availability_rows,
    "list_blood_banks": _blood_bank_rows,
}


def run_tool(tool_name: str, arguments: dict[str, Any]) -> ToolResult:
    """Validate, then run. There is no path to a query that skips validation."""
    criteria = validate_arguments(tool_name, arguments)
    return ToolResult(
        tool=tool_name, criteria=criteria, rows=RUNNERS[tool_name](criteria)
    )
