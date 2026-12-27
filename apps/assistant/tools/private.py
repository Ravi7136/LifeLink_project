"""Tier B: questions about the asker's own records.

AD-5 draws the line here. Tier A rows are already public on the website, so they
may cross the network to a model provider. Tier B rows are not: a request
carries a patient's ward and a clinical need, and no amount of prompt
instruction makes sending that acceptable.

**This module deliberately goes further than the architecture spine.** The spine
has the model classify intent for both tiers and then renders Tier B from
templates. Here, Tier B is detected locally by regular expression *before* any
provider call, so a question about someone's own request never reaches a
provider at all - not the record, and not even the question text, which may
itself name a ward or a diagnosis. The cost is a cruder intent match; the gain
is that the privacy claim holds without depending on a prompt being obeyed.

A missed detection is safe: the question falls through to Tier A, which answers
from public data. Nothing private can leak by that route.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from apps.requests.models import BloodRequest
from apps.requests.selectors import requests_visible_to

# References are the public handle for a request, and a user may paste their own -
# in whatever case their keyboard produced. Matched case-insensitively and
# upper-cased before any lookup, because the stored form is upper case.
REFERENCE_PATTERN = re.compile(r"\bLL-[0-9A-F]{8}\b", re.IGNORECASE)

# "my request", "our requests", "status of my order", "did they accept mine"
POSSESSIVE = r"(?:my|mine|our|ours|i\s|i'?ve|we\s|we'?ve)"
SUBJECT = r"(?:request|requests|status|order|orders|application|enquiry)"

TIER_B_PATTERNS = (
    re.compile(rf"\b{POSSESSIVE}\b[^.?!]{{0,40}}\b{SUBJECT}\b", re.IGNORECASE),
    re.compile(rf"\b{SUBJECT}\b[^.?!]{{0,40}}\b{POSSESSIVE}\b", re.IGNORECASE),
    re.compile(r"\b(?:what|where|how)\b[^.?!]{0,30}\bmy\b", re.IGNORECASE),
)

MAX_PRIVATE_ROWS = 20


@dataclass(frozen=True)
class PrivateResult:
    """The asker's own requests, as model objects for a template to render.

    These are ORM objects on purpose. There is no dict or JSON form of a Tier B
    row anywhere in the codebase, because the moment one exists somebody will
    pass it to a prompt builder. If you need to serialise this, stop and ask
    whether you are about to break AD-5.
    """

    requests: list[BloodRequest] = field(default_factory=list)
    reference_asked: str = ""

    @property
    def is_empty(self) -> bool:
        return not self.requests

    @property
    def reference_not_found(self) -> bool:
        """A reference was named but nothing matched within what this user may
        see. Deliberately indistinguishable from "no such request" - telling the
        asker it exists but is not theirs would be an answer in itself."""
        return bool(self.reference_asked) and self.is_empty


def detect_tier_b(question: str) -> dict | None:
    """Is this a question about the asker's own records?

    Returns the extracted criteria (possibly empty) when it is, or None when it
    is not. Runs before any provider call.
    """
    if not question:
        return None

    reference = REFERENCE_PATTERN.search(question)
    if reference:
        return {"reference": reference.group(0).upper()}

    for pattern in TIER_B_PATTERNS:
        if pattern.search(question):
            return {}
    return None


def my_requests(user, reference: str = "") -> PrivateResult:
    """The asker's own requests, scoped by the same selector the pages use.

    Visibility is not re-implemented here: `requests_visible_to` already knows
    that a donor sees only what they raised, hospital staff also see their
    hospitals' requests, and blood bank staff see what was routed to them. A
    reference outside that set returns nothing.
    """
    queryset = requests_visible_to(user)
    if reference:
        queryset = queryset.filter(reference=reference.upper())

    return PrivateResult(
        requests=list(queryset[:MAX_PRIVATE_ROWS]),
        reference_asked=reference.upper() if reference else "",
    )
