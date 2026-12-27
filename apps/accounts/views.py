from django.contrib import messages
from django.contrib.auth import login as auth_login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse

from apps.accounts.forms import EmailLoginForm, RegistrationForm
from apps.accounts.models import User
from apps.core.enums import MembershipStatus, OrgRole, OrgType, Role
from apps.core.permissions import (
    default_dashboard_url,
    organizations_of,
    role_required,
    STAFF_ROLE_ORG_TYPE,
)
from apps.organizations.models import OrganizationMember


class LifeLinkLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = EmailLoginForm
    redirect_authenticated_user = True

    def get_success_url(self):
        return reverse(default_dashboard_url(self.request.user))


class LifeLinkLogoutView(LogoutView):
    next_page = "core:home"


def register(request):
    if request.user.is_authenticated:
        return redirect(default_dashboard_url(request.user))

    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        with transaction.atomic():
            user = User.objects.create_user(
                email=data["email"],
                password=data["password2"],
                full_name=data["full_name"],
                contact_number=data.get("contact_number", ""),
                role=data["role"],
            )
            # POC simplification: staff are granted an active membership on the
            # spot. A real deployment would hold this pending until an existing
            # manager at that organization approves it. Recorded in Limitations.
            if STAFF_ROLE_ORG_TYPE.get(data["role"]) is not None:
                OrganizationMember.objects.create(
                    user=user,
                    organization=data["organization"],
                    org_role=OrgRole.STAFF,
                    membership_status=MembershipStatus.ACTIVE,
                )
        auth_login(request, user)
        messages.success(request, "Account created. Welcome to LifeLink.")
        return redirect(default_dashboard_url(user))

    return render(
        request,
        "accounts/register.html",
        {"form": form, "staff_roles": list(STAFF_ROLE_ORG_TYPE.keys())},
    )


@login_required
def dashboard(request):
    """One entry point; the role decides where it lands."""
    return redirect(default_dashboard_url(request.user))


@role_required(Role.DONOR)
def donor_dashboard(request):
    return render(
        request,
        "accounts/dashboard_donor.html",
        {"my_requests": request.user.blood_requests.all()[:10]},
    )


@role_required(Role.HOSPITAL_STAFF)
def hospital_dashboard(request):
    from apps.requests.selectors import OPEN_STATUSES, requests_visible_to

    visible = requests_visible_to(request.user)
    return render(
        request,
        "accounts/dashboard_hospital.html",
        {
            "organizations": organizations_of(request.user, OrgType.HOSPITAL),
            "open_requests": visible.filter(status__in=OPEN_STATUSES)[:10],
            "open_count": visible.filter(status__in=OPEN_STATUSES).count(),
            "total_count": visible.count(),
        },
    )


@role_required(Role.BLOOD_BANK_STAFF)
def blood_bank_dashboard(request):
    from apps.requests.selectors import OPEN_STATUSES, incoming_for_blood_banks

    organizations = organizations_of(request.user, OrgType.BLOOD_BANK)
    incoming = incoming_for_blood_banks(request.user)
    return render(
        request,
        "accounts/dashboard_blood_bank.html",
        {
            "organizations": organizations,
            "open_requests": incoming.filter(status__in=OPEN_STATUSES)[:10],
            "open_count": incoming.filter(status__in=OPEN_STATUSES).count(),
            "stale_count": sum(
                1
                for organization in organizations
                for record in organization.inventory.all()
                if record.is_stale
            ),
        },
    )


@role_required(Role.ADMIN)
def admin_dashboard(request):
    from apps.organizations.models import Organization

    return render(
        request,
        "accounts/dashboard_admin.html",
        {
            "organizations": Organization.objects.all()[:20],
            "user_count": User.objects.count(),
        },
    )
