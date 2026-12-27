from django.db.models import Count
from django.shortcuts import get_object_or_404, render
from django.urls import reverse

from apps.core.enums import OrgType, VerificationStatus
from apps.inventory.selectors import inventory_for_organization
from apps.organizations.models import Organization


def public_blood_banks():
    """Only verified blood banks are public. Hospitals are not listed publicly -
    nothing a visitor needs is behind a hospital record."""
    return Organization.objects.filter(
        org_type=OrgType.BLOOD_BANK,
        verification_status=VerificationStatus.VERIFIED,
    )


def blood_bank_list(request):
    city = request.GET.get("city", "").strip()
    banks = public_blood_banks()
    if city:
        banks = banks.filter(city__icontains=city)
    return render(
        request,
        "organizations/blood_bank_list.html",
        {"banks": banks, "city": city},
    )


def blood_bank_map(request):
    """Verified blood banks on a map, from coordinates already in the database.

    AD-13: nothing is geocoded here. Coordinates were written once, at the time
    the organization was recorded, so this view is a plain read no matter how
    many markers it draws.

    The server also renders the same banks as a list below the map. That is not
    duplication - requirements 6.5 is satisfied by the list alone, so when the
    OpenStreetMap tiles cannot be reached (no network on demo day) the page
    still answers the question it was opened to answer.
    """
    # The inventory count is annotated rather than counted per bank: a marker
    # loop issuing its own query each time would make the page cost grow with
    # the number of blood banks on the network.
    banks = list(public_blood_banks().annotate(inventory_rows=Count("inventory")))
    mappable = [bank for bank in banks if bank.is_mappable]

    markers = [
        {
            "name": bank.name,
            "city": bank.city,
            "address": bank.address,
            "telephone": bank.contact_number,
            "lat": float(bank.latitude),
            "lng": float(bank.longitude),
            "url": reverse("organizations:blood_bank_detail", args=[bank.pk]),
            "rows": bank.inventory_rows,
        }
        for bank in mappable
    ]

    return render(
        request,
        "organizations/blood_bank_map.html",
        {
            "banks": banks,
            "markers": markers,
            "unmapped_count": len(banks) - len(mappable),
        },
    )


def blood_bank_detail(request, pk):
    """A 404 for an unverified or non-blood-bank organization, not a 403.

    The queryset is narrowed before the lookup rather than filtered after, so an
    id that should not be public is indistinguishable from one that does not
    exist.
    """
    bank = get_object_or_404(public_blood_banks(), pk=pk)
    return render(
        request,
        "organizations/blood_bank_detail.html",
        {"bank": bank, "records": inventory_for_organization(bank)},
    )
