"""Writes to inventory.

Everything that changes a recorded quantity goes through here, so three things
can never be forgotten at a call site: the acting user is stamped, the
timestamp moves, and the row belongs to the organization being acted on.
"""

from django.core.exceptions import PermissionDenied
from django.db import transaction

from apps.inventory.models import InventoryRecord


@transaction.atomic
def record_quantity(*, organization, blood_group, component, quantity: int, user):
    """Upsert one (organization, group, component) row.

    Re-recording the same number is a meaningful act, not a no-op: it moves
    last_updated_at, which is how a blood bank says "still accurate" and clears
    the stale badge. So this always saves.
    """
    if quantity < 0:
        raise ValueError("A recorded quantity cannot be negative.")

    record, created = InventoryRecord.objects.get_or_create(
        organization=organization,
        blood_group=blood_group,
        component=component,
        defaults={"recorded_quantity": quantity, "updated_by": user},
    )
    if not created:
        record.recorded_quantity = quantity
        record.updated_by = user
        # last_updated_at is auto_now, so plain save() moves it.
        record.save(update_fields=["recorded_quantity", "updated_by", "last_updated_at"])
    return record


def row_for_organization(pk: int, organization) -> InventoryRecord:
    """Fetch a row and prove it belongs to this organization.

    The organization comes from the URL and has already been membership-checked;
    the row id has not. Without this pairing, staff at one blood bank could edit
    another bank's row by quoting their own organization and someone else's row
    id. Tested in apps/inventory/tests.py.
    """
    record = (
        InventoryRecord.objects.select_related("blood_group", "component")
        .filter(pk=pk)
        .first()
    )
    if record is None or record.organization_id != organization.id:
        raise PermissionDenied("That inventory row does not belong to this organization.")
    return record


def delete_row(*, pk: int, organization) -> None:
    row_for_organization(pk, organization).delete()
