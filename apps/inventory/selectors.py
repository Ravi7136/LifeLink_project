"""Read queries for blood availability.

Kept out of the views so the assistant's tool layer (day 7) can call exactly the
same query the public page uses. One query, one set of rules - the assistant
cannot accidentally see more than the page shows.
"""

from django.db.models import QuerySet

from apps.core.enums import OrgType, VerificationStatus
from apps.inventory.models import InventoryRecord


def search_availability(
    *,
    blood_group: str = "",
    component: str = "",
    city: str = "",
    include_zero: bool = False,
    limit: int = 100,
) -> QuerySet[InventoryRecord]:
    """Recorded availability at verified blood banks.

    Public data only: this returns inventory rows, which carry no personal
    information. Unverified blood banks are excluded so the public page never
    advertises an organization nobody has checked.

    Every caller must render `last_updated_at` alongside `recorded_quantity`
    (AD-11). The template partial does this; so must the assistant.
    """
    qs = InventoryRecord.objects.select_related(
        "organization", "blood_group", "component"
    ).filter(
        organization__org_type=OrgType.BLOOD_BANK,
        organization__verification_status=VerificationStatus.VERIFIED,
    )

    if blood_group:
        qs = qs.filter(blood_group__code=blood_group)
    if component:
        qs = qs.filter(component__name=component)
    if city:
        qs = qs.filter(organization__city__icontains=city.strip())
    if not include_zero:
        qs = qs.filter(recorded_quantity__gt=0)

    return qs.order_by("-recorded_quantity", "organization__name")[:limit]


def inventory_for_organization(organization) -> QuerySet[InventoryRecord]:
    """Every recorded row for one blood bank, zero quantities included.

    Zeroes are shown here on purpose: "we hold none of this" is useful to a
    visitor, and hiding it would read as "not stocked" instead.
    """
    return (
        InventoryRecord.objects.select_related("blood_group", "component")
        .filter(organization=organization)
        .order_by("component__name", "blood_group__code")
    )
