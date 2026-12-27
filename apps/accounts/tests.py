"""RBAC enforcement tests.

These exist because AD-4 says authorization is enforced in the application
layer. The point of the direct-URL tests is that hiding a dashboard link proves
nothing - the view itself has to refuse.
"""

from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.core.enums import (
    AccountStatus,
    MembershipStatus,
    OrgType,
    Role,
    VerificationStatus,
)
from apps.core.permissions import require_membership
from apps.organizations.models import Organization, OrganizationMember

PASSWORD = "a-str0ng-demo-passphrase"

DASHBOARDS = {
    Role.DONOR: "accounts:donor_dashboard",
    Role.HOSPITAL_STAFF: "accounts:hospital_dashboard",
    Role.BLOOD_BANK_STAFF: "accounts:blood_bank_dashboard",
    Role.ADMIN: "accounts:admin_dashboard",
}


def make_user(email, role):
    return User.objects.create_user(
        email=email, password=PASSWORD, full_name=email.split("@")[0], role=role
    )


class AnonymousAccessTests(TestCase):
    def test_every_dashboard_redirects_anonymous_to_login(self):
        for role, name in DASHBOARDS.items():
            with self.subTest(role=role):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("accounts:login"), response.url)

    def test_public_availability_page_needs_no_login(self):
        self.assertEqual(self.client.get(reverse("core:home")).status_code, 200)


class WrongRoleIsForbiddenTests(TestCase):
    """Direct-URL access attempts: the view must return 403, not the page."""

    def test_each_role_is_refused_every_other_dashboard(self):
        for role in DASHBOARDS:
            user = make_user(f"{role}@example.com", role)
            self.client.force_login(user)
            for other_role, name in DASHBOARDS.items():
                if other_role == role:
                    continue
                with self.subTest(role=role, forbidden=other_role):
                    response = self.client.get(reverse(name))
                    self.assertEqual(response.status_code, 403)
            self.client.logout()

    def test_each_role_reaches_its_own_dashboard(self):
        for role, name in DASHBOARDS.items():
            user = make_user(f"own-{role}@example.com", role)
            self.client.force_login(user)
            with self.subTest(role=role):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)
            self.client.logout()

    def test_suspended_account_is_refused_its_own_dashboard(self):
        user = make_user("suspended@example.com", Role.DONOR)
        user.account_status = AccountStatus.SUSPENDED
        user.save()
        self.client.force_login(user)
        response = self.client.get(reverse("accounts:donor_dashboard"))
        self.assertEqual(response.status_code, 403)


class MembershipScopingTests(TestCase):
    """Holding a role is not enough - the membership must name the organization."""

    def setUp(self):
        self.bank_a = Organization.objects.create(
            name="Bank A", org_type=OrgType.BLOOD_BANK, city="Hyderabad",
            verification_status=VerificationStatus.VERIFIED,
        )
        self.bank_b = Organization.objects.create(
            name="Bank B", org_type=OrgType.BLOOD_BANK, city="Pune",
            verification_status=VerificationStatus.VERIFIED,
        )
        self.staff = make_user("staff-a@example.com", Role.BLOOD_BANK_STAFF)
        OrganizationMember.objects.create(
            user=self.staff,
            organization=self.bank_a,
            membership_status=MembershipStatus.ACTIVE,
        )

    def test_member_passes_for_own_organization(self):
        self.assertIsNotNone(require_membership(self.staff, self.bank_a))

    def test_member_is_denied_another_organization(self):
        with self.assertRaises(PermissionDenied):
            require_membership(self.staff, self.bank_b)

    def test_revoked_membership_is_denied(self):
        OrganizationMember.objects.filter(user=self.staff).update(
            membership_status=MembershipStatus.REVOKED
        )
        with self.assertRaises(PermissionDenied):
            require_membership(self.staff, self.bank_a)

    def test_dashboard_lists_only_own_organizations(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse("accounts:blood_bank_dashboard"))
        self.assertContains(response, "Bank A")
        self.assertNotContains(response, "Bank B")


class RegistrationTests(TestCase):
    def setUp(self):
        self.bank = Organization.objects.create(
            name="Registration Bank", org_type=OrgType.BLOOD_BANK, city="Hyderabad"
        )
        self.hospital = Organization.objects.create(
            name="Registration Hospital", org_type=OrgType.HOSPITAL, city="Hyderabad"
        )

    def _post(self, **overrides):
        payload = {
            "full_name": "Test Person",
            "email": "new@example.com",
            "contact_number": "",
            "role": Role.DONOR,
            "organization": "",
            "password1": PASSWORD,
            "password2": PASSWORD,
        }
        payload.update(overrides)
        return self.client.post(reverse("accounts:register"), payload)

    def test_donor_registers_without_an_organization(self):
        self._post()
        user = User.objects.get(email="new@example.com")
        self.assertEqual(user.role, Role.DONOR)
        self.assertEqual(user.memberships.count(), 0)

    def test_staff_registration_creates_an_active_membership(self):
        self._post(
            email="banker@example.com",
            role=Role.BLOOD_BANK_STAFF,
            organization=self.bank.id,
        )
        user = User.objects.get(email="banker@example.com")
        membership = user.memberships.get()
        self.assertEqual(membership.organization, self.bank)
        self.assertEqual(membership.membership_status, MembershipStatus.ACTIVE)

    def test_staff_registration_requires_an_organization(self):
        self._post(email="noorg@example.com", role=Role.BLOOD_BANK_STAFF)
        self.assertFalse(User.objects.filter(email="noorg@example.com").exists())

    def test_staff_registration_rejects_mismatched_organization_type(self):
        self._post(
            email="wrongtype@example.com",
            role=Role.BLOOD_BANK_STAFF,
            organization=self.hospital.id,
        )
        self.assertFalse(User.objects.filter(email="wrongtype@example.com").exists())

    def test_admin_role_cannot_be_self_assigned(self):
        self._post(email="wannabe@example.com", role=Role.ADMIN)
        self.assertFalse(User.objects.filter(email="wannabe@example.com").exists())

    def test_duplicate_email_is_rejected(self):
        make_user("taken@example.com", Role.DONOR)
        self._post(email="taken@example.com")
        self.assertEqual(User.objects.filter(email="taken@example.com").count(), 1)

    def test_password_is_hashed_not_stored(self):
        self._post(email="hashed@example.com")
        user = User.objects.get(email="hashed@example.com")
        self.assertNotEqual(user.password, PASSWORD)
        self.assertTrue(user.check_password(PASSWORD))


class PageRendersTests(TestCase):
    def test_register_and_login_pages_render(self):
        for name in ("accounts:register", "accounts:login"):
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)

    def test_dashboard_router_sends_user_to_their_role_dashboard(self):
        user = make_user("router@example.com", Role.HOSPITAL_STAFF)
        self.client.force_login(user)
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertRedirects(response, reverse("accounts:hospital_dashboard"))


class LoginRoutingTests(TestCase):
    def test_login_lands_on_the_role_dashboard(self):
        for role, name in DASHBOARDS.items():
            email = f"routing-{role}@example.com"
            make_user(email, role)
            with self.subTest(role=role):
                response = self.client.post(
                    reverse("accounts:login"),
                    {"username": email, "password": PASSWORD},
                )
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, reverse(name))
            self.client.logout()
