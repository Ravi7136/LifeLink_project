"""Authorization helpers.

AD-4: authorization is enforced in the application layer, always. Hiding a link
in a template is presentation, never protection - every view that exposes or
changes data guards itself with something from this module.

The rule for staff views: holding a role is not enough. Acting on an
organization requires an *active membership* in that specific organization, so
blood bank staff at one bank cannot touch another bank's inventory.
"""

from functools import wraps

from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect

from apps.core.enums import AccountStatus, MembershipStatus, OrgType, Role


def is_active_account(user) -> bool:
    return (
        user.is_authenticated
        and user.is_active
        and user.account_status == AccountStatus.ACTIVE
    )


def role_required(*roles):
    """Allow only the named roles. Anonymous users are sent to login;
    authenticated users with the wrong role get 403, never a redirect loop."""

    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect("accounts:login")
            if not is_active_account(request.user):
                raise PermissionDenied("This account is not active.")
            if request.user.role not in roles:
                raise PermissionDenied("Your role cannot access this page.")
            return view(request, *args, **kwargs)

        return wrapped

    return decorator


def memberships_of(user, org_type: str | None = None):
    """The organizations this user may act for, as a queryset of memberships."""
    from apps.organizations.models import OrganizationMember

    if not is_active_account(user):
        return OrganizationMember.objects.none()
    qs = OrganizationMember.objects.select_related("organization").filter(
        user=user, membership_status=MembershipStatus.ACTIVE
    )
    if org_type is not None:
        qs = qs.filter(organization__org_type=org_type)
    return qs


def organizations_of(user, org_type: str | None = None):
    """The Organization rows this user may act for."""
    from apps.organizations.models import Organization

    ids = memberships_of(user, org_type).values_list("organization_id", flat=True)
    return Organization.objects.filter(id__in=ids)


def require_membership(user, organization, org_type: str | None = None):
    """Raise unless the user has an active membership in *this* organization.

    Call this in every staff view that reads or writes organization-scoped data,
    after resolving the organization from the URL. Returns the membership so the
    caller can read org_role from it.
    """
    membership = memberships_of(user, org_type).filter(organization=organization).first()
    if membership is None:
        raise PermissionDenied("You are not a member of this organization.")
    return membership


def is_admin(user) -> bool:
    return is_active_account(user) and user.role == Role.ADMIN


def is_blood_bank_staff(user) -> bool:
    return is_active_account(user) and user.role == Role.BLOOD_BANK_STAFF


def is_hospital_staff(user) -> bool:
    return is_active_account(user) and user.role == Role.HOSPITAL_STAFF


def default_dashboard_url(user) -> str:
    """Where a signed-in user belongs. One mapping, so login, registration and
    the dashboard router cannot disagree about it."""
    return {
        Role.ADMIN: "accounts:admin_dashboard",
        Role.BLOOD_BANK_STAFF: "accounts:blood_bank_dashboard",
        Role.HOSPITAL_STAFF: "accounts:hospital_dashboard",
        Role.DONOR: "accounts:donor_dashboard",
    }.get(user.role, "accounts:donor_dashboard")


STAFF_ROLE_ORG_TYPE = {
    Role.BLOOD_BANK_STAFF: OrgType.BLOOD_BANK,
    Role.HOSPITAL_STAFF: OrgType.HOSPITAL,
}
