"""Read queries for blood requests, scoped by who is asking.

A blood request carries a patient's location and a clinical need, so this is the
most sensitive data in the project. Visibility is computed here, once, from the
database - never from a template check and never from a URL parameter.

AD-5 ties into this: the assistant's Tier B answers are built from these same
querysets, so a record the assistant must not reveal is a record this module
never returns.
"""

from django.db.models import Q, QuerySet

from apps.core.enums import OrgType, RequestStatus, Role
from apps.core.permissions import is_active_account, organizations_of
from apps.requests.models import BloodRequest


def _base() -> QuerySet[BloodRequest]:
    return BloodRequest.objects.select_related(
        "blood_group",
        "component",
        "requester_user",
        "requester_organization",
        "fulfilling_organization",
    )


def requests_visible_to(user) -> QuerySet[BloodRequest]:
    """Every request this user is entitled to see, and nothing else.

    - a donor or individual sees only the requests they raised
    - hospital staff also see requests raised on behalf of their hospitals
    - blood bank staff see requests routed to their blood banks
    - an administrator sees all of them
    """
    if not is_active_account(user):
        return BloodRequest.objects.none()

    if user.role == Role.ADMIN:
        return _base()

    # Everyone can see what they raised themselves, whatever their role.
    visible = Q(requester_user=user)

    if user.role == Role.HOSPITAL_STAFF:
        hospitals = organizations_of(user, OrgType.HOSPITAL)
        visible |= Q(requester_organization__in=hospitals)

    if user.role == Role.BLOOD_BANK_STAFF:
        banks = organizations_of(user, OrgType.BLOOD_BANK)
        visible |= Q(fulfilling_organization__in=banks)

    return _base().filter(visible).distinct()


def get_visible_request(user, reference: str) -> BloodRequest | None:
    """Look one up by reference, within what this user may see.

    Returning None for "exists but not yours" is deliberate: the view turns it
    into a 404, so guessing references tells a stranger nothing.
    """
    return requests_visible_to(user).filter(reference=reference).first()


def incoming_for_blood_banks(user, organization=None) -> QuerySet[BloodRequest]:
    """Requests routed to this user's blood banks - the staff work queue.

    This queryset is also the authority for *acting* on a request, not just
    reading it: a request it does not return is one this user may neither see
    nor answer. Pass `organization` to narrow to a single blood bank, which the
    queue page does so one bank's staff never act out of another's screen.
    """
    banks = organizations_of(user, OrgType.BLOOD_BANK)
    if organization is not None:
        banks = banks.filter(pk=organization.pk)
    return _base().filter(fulfilling_organization__in=banks)


def get_actionable_request(user, reference: str, organization=None) -> BloodRequest | None:
    """One request this user's blood bank may answer, or None."""
    return (
        incoming_for_blood_banks(user, organization)
        .filter(reference=reference)
        .first()
    )


# Requests still needing an answer from the blood bank, newest first.
OPEN_STATUSES = (RequestStatus.SUBMITTED, RequestStatus.ACKNOWLEDGED)


def open_incoming_count(user) -> int:
    return incoming_for_blood_banks(user).filter(status__in=OPEN_STATUSES).count()
