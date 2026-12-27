from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.core.enums import OrgType, Role
from apps.core.permissions import require_membership, role_required
from apps.inventory.forms import AvailabilitySearchForm, InventoryRowForm, QuantityForm
from apps.inventory.selectors import inventory_for_organization, search_availability
from apps.inventory.services import delete_row, record_quantity, row_for_organization
from apps.organizations.models import Organization

# --------------------------------------------------------------------------
# Public search
# --------------------------------------------------------------------------


def search_context(request) -> dict:
    """Shared by the full page and the htmx fragment, so both can never drift."""
    form = AvailabilitySearchForm(request.GET or None)
    criteria = form.criteria()
    return {
        "form": form,
        "records": list(search_availability(**criteria)),
        "searched": bool(request.GET),
    }


def search_results(request):
    """AD-14: htmx swaps this fragment into the results slot and nothing else.

    It is also a valid standalone response, so a visitor without JavaScript
    still gets results from the plain GET form.

    The HX-Push-Url header points the address bar at the search page carrying
    the same query string - never at this fragment URL. Pushing the fragment URL
    would leave a reload showing a bare, unstyled table.
    """
    response = render(request, "partials/search_results.html", search_context(request))
    query = request.GET.urlencode()
    response["HX-Push-Url"] = reverse("core:home") + (f"?{query}" if query else "")
    return response


# --------------------------------------------------------------------------
# Staff inventory management
# --------------------------------------------------------------------------


def _staff_organization(request, org_pk):
    """Resolve the blood bank from the URL and prove this user may act for it.

    AD-4: every management view starts here. The role decorator says "a blood
    bank employee"; this says "an employee of *this* blood bank".
    """
    organization = get_object_or_404(
        Organization, pk=org_pk, org_type=OrgType.BLOOD_BANK
    )
    require_membership(request.user, organization, OrgType.BLOOD_BANK)
    return organization


def _row_context(request, organization, record, form=None):
    return {
        "organization": organization,
        "r": record,
        "form": form or _quantity_form(record),
    }


def _quantity_form(record) -> QuantityForm:
    return QuantityForm(initial={"recorded_quantity": record.recorded_quantity})


def _manage_context(organization, add_form) -> dict:
    """Each row carries its own bound-for-display quantity form, so the row
    partial renders identically here and in the htmx response."""
    return {
        "organization": organization,
        "rows": [
            {"r": record, "form": _quantity_form(record)}
            for record in inventory_for_organization(organization)
        ],
        "add_form": add_form,
    }


@role_required(Role.BLOOD_BANK_STAFF)
def manage_inventory(request, org_pk):
    organization = _staff_organization(request, org_pk)
    return render(
        request,
        "inventory/manage.html",
        _manage_context(organization, InventoryRowForm()),
    )


@role_required(Role.BLOOD_BANK_STAFF)
@require_POST
def update_row(request, org_pk, pk):
    """Re-record one quantity. Returns the row fragment for an htmx swap."""
    organization = _staff_organization(request, org_pk)
    record = row_for_organization(pk, organization)
    form = QuantityForm(request.POST)

    if form.is_valid():
        record = record_quantity(
            organization=organization,
            blood_group=record.blood_group,
            component=record.component,
            quantity=form.cleaned_data["recorded_quantity"],
            user=request.user,
        )
        form = None  # re-initialise from the saved row

    if request.headers.get("HX-Request"):
        return render(
            request,
            "partials/inventory_row.html",
            _row_context(request, organization, record, form),
        )
    return redirect("inventory:manage", org_pk=organization.pk)


@role_required(Role.BLOOD_BANK_STAFF)
def add_row(request, org_pk):
    organization = _staff_organization(request, org_pk)
    form = InventoryRowForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        record_quantity(
            organization=organization,
            blood_group=form.cleaned_data["blood_group"],
            component=form.cleaned_data["component"],
            quantity=form.cleaned_data["recorded_quantity"],
            user=request.user,
        )
        messages.success(
            request,
            f"Recorded {form.cleaned_data['blood_group']} "
            f"{form.cleaned_data['component']}.",
        )
        return redirect("inventory:manage", org_pk=organization.pk)

    return render(request, "inventory/manage.html", _manage_context(organization, form))


@role_required(Role.BLOOD_BANK_STAFF)
@require_POST
def remove_row(request, org_pk, pk):
    organization = _staff_organization(request, org_pk)
    delete_row(pk=pk, organization=organization)
    messages.success(request, "Inventory row removed.")
    return redirect("inventory:manage", org_pk=organization.pk)
