from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.enums import (
    OrgType,
    RequestStatus,
    Role,
    VerificationStatus,
    can_transition,
)
from apps.core.permissions import require_membership, role_required
from apps.organizations.models import Organization
from apps.requests.forms import BloodRequestForm, StatusChangeForm
from apps.requests.selectors import (
    OPEN_STATUSES,
    get_actionable_request,
    get_visible_request,
    incoming_for_blood_banks,
    requests_visible_to,
)
from apps.requests.services import IllegalTransition, cancel_request, change_status, create_request

# Roles that may raise a request. Blood bank staff answer requests; they do not
# raise them, and an administrator oversees rather than participates.
CAN_RAISE = (Role.DONOR, Role.HOSPITAL_STAFF)

# The three answers a blood bank can give, each mapped to the status it sets.
# The transition table decides whether the move is legal from where the request
# currently stands; this dict only says what the button means.
STAFF_ACTIONS = {
    "acknowledge": RequestStatus.ACKNOWLEDGED,
    "fulfil": RequestStatus.FULFILLED,
    "decline": RequestStatus.DECLINED,
}


def _visible_or_404(user, reference):
    """A request the user may not see is indistinguishable from one that does
    not exist. References are short, so this matters."""
    blood_request = get_visible_request(user, reference)
    if blood_request is None:
        raise Http404("No such request.")
    return blood_request


@role_required(*CAN_RAISE)
def create(request):
    """Raise a request. A blood bank can be preselected from its public page."""
    initial = {}
    bank_pk = request.GET.get("blood_bank")
    if bank_pk:
        bank = Organization.objects.filter(
            pk=bank_pk,
            org_type=OrgType.BLOOD_BANK,
            verification_status=VerificationStatus.VERIFIED,
        ).first()
        if bank is not None:
            initial["fulfilling_organization"] = bank

    form = BloodRequestForm(request.POST or None, user=request.user, initial=initial)

    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            blood_request = create_request(
                requester_user=request.user,
                blood_group=data["blood_group"],
                component=data["component"],
                requested_quantity=data["requested_quantity"],
                location=data["location"],
                required_by=data.get("required_by"),
                notes=data.get("notes", ""),
                requester_organization=data.get("requester_organization"),
                fulfilling_organization=data.get("fulfilling_organization"),
            )
        except (ValidationError, PermissionDenied) as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(
                request,
                f"Request {blood_request.reference} raised. "
                "It is a request, not a reservation.",
            )
            return redirect("requests:detail", reference=blood_request.reference)

    return render(request, "requests/create.html", {"form": form})


@login_required
def my_requests(request):
    """Everything this user may see, which for a donor is only their own."""
    return render(
        request,
        "requests/list.html",
        {"requests": requests_visible_to(request.user)},
    )


def _staff_actions_for(user, blood_request):
    """The answers this user may give right now, filtered by the transition
    table. The buttons on screen are derived from the same rule the service
    enforces, so a visible button can never be a refused action."""
    if user.role != Role.BLOOD_BANK_STAFF:
        return []
    if get_actionable_request(user, blood_request.reference) is None:
        return []
    return [
        {"action": action, "label": status.label, "status": status}
        for action, status in STAFF_ACTIONS.items()
        if can_transition(blood_request.status, status)
    ]


@login_required
def detail(request, reference):
    blood_request = _visible_or_404(request.user, reference)
    return render(
        request,
        "requests/detail.html",
        {
            "r": blood_request,
            "history": blood_request.status_history.select_related("changed_by"),
            "can_cancel": (
                blood_request.requester_user_id == request.user.id
                and blood_request.status
                in (RequestStatus.SUBMITTED, RequestStatus.ACKNOWLEDGED)
            ),
            "staff_actions": _staff_actions_for(request.user, blood_request),
            "form": StatusChangeForm(),
        },
    )


@login_required
@require_POST
def cancel(request, reference):
    blood_request = _visible_or_404(request.user, reference)
    form = StatusChangeForm(request.POST)
    remarks = form.cleaned_data.get("remarks", "") if form.is_valid() else ""

    try:
        cancel_request(
            blood_request=blood_request, user=request.user, remarks=remarks
        )
    except PermissionDenied:
        # Visible to this user, but not theirs to withdraw - hospital colleagues
        # and the answering blood bank can read it without being able to cancel.
        raise
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    else:
        messages.success(request, f"Request {reference} withdrawn.")

    return redirect("requests:detail", reference=reference)


# --------------------------------------------------------------------------
# Blood bank side: the incoming queue and the three answers
# --------------------------------------------------------------------------


@role_required(Role.BLOOD_BANK_STAFF)
def incoming(request, org_pk):
    """One blood bank's work queue.

    The organization is membership-checked, then the queryset is narrowed to it,
    so staff at a bank with two branches cannot answer out of the wrong screen.
    """
    organization = get_object_or_404(
        Organization, pk=org_pk, org_type=OrgType.BLOOD_BANK
    )
    require_membership(request.user, organization, OrgType.BLOOD_BANK)

    queue = incoming_for_blood_banks(request.user, organization)
    return render(
        request,
        "requests/incoming.html",
        {
            "organization": organization,
            "open_requests": queue.filter(status__in=OPEN_STATUSES),
            "closed_requests": queue.exclude(status__in=OPEN_STATUSES)[:20],
        },
    )


@role_required(Role.BLOOD_BANK_STAFF)
@require_POST
def act(request, reference, action):
    """Acknowledge, fulfil or decline a request routed to this user's bank.

    Authority and visibility come from the same lookup: a request the queue does
    not return is one this user may neither read nor answer, so an unknown and
    an unauthorised reference are both 404.
    """
    new_status = STAFF_ACTIONS.get(action)
    if new_status is None:
        raise Http404("No such action.")

    blood_request = get_actionable_request(request.user, reference)
    if blood_request is None:
        raise Http404("No such request.")

    form = StatusChangeForm(request.POST)
    remarks = form.cleaned_data.get("remarks", "") if form.is_valid() else ""

    try:
        change_status(
            blood_request=blood_request,
            new_status=new_status,
            user=request.user,
            remarks=remarks,
        )
    except IllegalTransition as exc:
        messages.error(request, exc.messages[0])
    else:
        messages.success(
            request,
            f"Request {reference} marked {new_status.label.lower()}. "
            "The requester can see this.",
        )

    return redirect("requests:detail", reference=reference)
