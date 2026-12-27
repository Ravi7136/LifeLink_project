"""Writes to blood requests.

AD-12: a status change and its history row are one transaction. Nothing in this
project may write `BloodRequest.status` directly - go through change_status, or
the request and its history will disagree and the traceability the requirements
ask for (7.8) becomes fiction.

AD-17: the transition table in apps.core.enums is the only authority on which
moves are legal. This module enforces it; it does not keep its own copy.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.enums import OrgType, RequestStatus, can_transition
from apps.core.permissions import memberships_of
from apps.requests.models import BloodRequest, RequestStatusHistory


class IllegalTransition(ValidationError):
    """A status move the transition table does not allow."""


@transaction.atomic
def create_request(
    *,
    requester_user,
    blood_group,
    component,
    requested_quantity: int,
    location: str,
    required_by=None,
    notes: str = "",
    requester_organization=None,
    fulfilling_organization=None,
) -> BloodRequest:
    """Raise a request and open its history in the same transaction.

    AD-16: requester_organization is who is asking (NULL for an individual
    patient), fulfilling_organization is who is being asked (NULL until routed).
    They are never the same field.
    """
    if requested_quantity < 1:
        raise ValidationError("A request must be for at least one unit.")

    if requester_organization is not None:
        # Staff may only raise requests on behalf of an organization they
        # actually belong to - the form offers a choice, so the choice is
        # re-checked here rather than trusted.
        if not memberships_of(requester_user).filter(
            organization=requester_organization
        ).exists():
            raise PermissionDenied(
                "You cannot raise a request on behalf of that organization."
            )

    if fulfilling_organization is not None:
        if fulfilling_organization.org_type != OrgType.BLOOD_BANK:
            raise ValidationError("A request can only be routed to a blood bank.")

    blood_request = BloodRequest.objects.create(
        requester_user=requester_user,
        requester_organization=requester_organization,
        fulfilling_organization=fulfilling_organization,
        blood_group=blood_group,
        component=component,
        requested_quantity=requested_quantity,
        location=location,
        required_by=required_by,
        notes=notes,
        status=RequestStatus.SUBMITTED,
    )
    RequestStatusHistory.objects.create(
        request=blood_request,
        previous_status="",
        new_status=RequestStatus.SUBMITTED,
        changed_by=requester_user,
        remarks="Request raised.",
    )
    return blood_request


@transaction.atomic
def change_status(
    *,
    blood_request: BloodRequest,
    new_status: str,
    user,
    remarks: str = "",
    fulfilling_organization=None,
) -> BloodRequest:
    """Move a request to a new status, recording who did it and when.

    The row is locked for the duration so two staff acknowledging at once cannot
    both win and leave two history rows claiming the same transition.
    """
    locked = BloodRequest.objects.select_for_update().get(pk=blood_request.pk)
    previous = locked.status

    if not can_transition(previous, new_status):
        raise IllegalTransition(
            f"A request cannot move from {previous} to {new_status}."
        )

    locked.status = new_status
    fields = ["status", "updated_at"]

    # A blood bank answering an unrouted request becomes its fulfiller. This is
    # the only place that field is assigned after creation.
    if fulfilling_organization is not None and locked.fulfilling_organization_id is None:
        locked.fulfilling_organization = fulfilling_organization
        fields.append("fulfilling_organization")

    locked.save(update_fields=fields)

    RequestStatusHistory.objects.create(
        request=locked,
        previous_status=previous,
        new_status=new_status,
        changed_by=user,
        remarks=remarks,
    )
    return locked


def cancel_request(*, blood_request: BloodRequest, user, remarks: str = "") -> BloodRequest:
    """Only the person who raised it may withdraw it."""
    if blood_request.requester_user_id != user.id:
        raise PermissionDenied("Only the requester can cancel this request.")
    return change_status(
        blood_request=blood_request,
        new_status=RequestStatus.CANCELLED,
        user=user,
        remarks=remarks or "Withdrawn by the requester.",
    )
