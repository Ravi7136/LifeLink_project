"""Project-wide sweeps.

Everything else in this suite tests one behaviour closely. These tests do the
opposite: they walk every route as every role, and then do it again against an
empty database, looking only for the failures that unit tests miss - a 500, a
template that assumes data exists, a page that crashes for the one role nobody
clicked through by hand.

The empty-database half matters more than it looks. The demo runs on seeded
data, so every "no records yet" branch is invisible until a marker tries it.
"""

from __future__ import annotations

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.assistant.llm import set_llm_override
from apps.assistant.llm.fake import DeadLLM
from apps.catalog.models import BloodComponent, BloodGroup
from apps.core.enums import MembershipStatus, OrgType, Role, VerificationStatus
from apps.inventory.models import InventoryRecord
from apps.organizations.models import Organization, OrganizationMember
from apps.requests.services import create_request

PASSWORD = "a-str0ng-demo-passphrase"

# Everything a visitor can reach with no account at all.
PUBLIC_ROUTES = [
    ("core:home", []),
    ("organizations:blood_bank_list", []),
    ("organizations:blood_bank_map", []),
    ("inventory:search_results", []),
    ("assistant:ask", []),
    ("accounts:login", []),
    ("accounts:register", []),
]


class PublicRouteSweepTests(TestCase):
    """Public pages must render for a stranger, with or without data."""

    def tearDown(self):
        set_llm_override(None)

    def test_every_public_route_renders_with_data(self):
        group = BloodGroup.objects.create(code="O-")
        component = BloodComponent.objects.create(name="Packed Red Cells")
        bank = Organization.objects.create(
            name="Sweep Bank", org_type=OrgType.BLOOD_BANK, city="Hyderabad",
            latitude=17.38, longitude=78.49,
            verification_status=VerificationStatus.VERIFIED,
        )
        InventoryRecord.objects.create(
            organization=bank, blood_group=group,
            component=component, recorded_quantity=5,
        )

        for name, args in PUBLIC_ROUTES:
            with self.subTest(route=name):
                response = self.client.get(reverse(name, args=args))
                self.assertEqual(response.status_code, 200)

    def test_every_public_route_renders_on_a_completely_empty_database(self):
        """No blood banks, no inventory, no reference data, no accounts."""
        for name, args in PUBLIC_ROUTES:
            with self.subTest(route=name):
                response = self.client.get(reverse(name, args=args))
                self.assertEqual(response.status_code, 200)

    def test_the_assistant_page_renders_with_no_provider_and_no_data(self):
        set_llm_override(DeadLLM())
        response = self.client.post(
            reverse("assistant:ask"), {"question": "Any O- in Hyderabad?"}
        )
        self.assertEqual(response.status_code, 200)

    def test_an_unknown_url_is_a_404_not_a_500(self):
        self.assertEqual(self.client.get("/no-such-page/").status_code, 404)

    def test_a_malformed_blood_bank_id_is_a_404(self):
        self.assertEqual(self.client.get("/blood-banks/999999/").status_code, 404)

    def test_a_malformed_request_reference_redirects_to_login(self):
        """Not a 500, and not a leak: an anonymous visitor is sent to log in
        before the reference is even looked up."""
        response = self.client.get("/requests/LL-NOTREAL1/")
        self.assertEqual(response.status_code, 302)


class EmptyStateTests(TestCase):
    """Every "nothing here yet" branch, rendered at least once."""

    @classmethod
    def setUpTestData(cls):
        cls.bank = Organization.objects.create(
            name="Empty Bank", org_type=OrgType.BLOOD_BANK, city="Hyderabad",
            verification_status=VerificationStatus.VERIFIED,
        )
        cls.hospital = Organization.objects.create(
            name="Empty Hospital", org_type=OrgType.HOSPITAL, city="Hyderabad",
            verification_status=VerificationStatus.VERIFIED,
        )
        cls.donor = cls._user("donor@example.com", Role.DONOR)
        cls.hospital_staff = cls._user(
            "hstaff@example.com", Role.HOSPITAL_STAFF, cls.hospital
        )
        cls.bank_staff = cls._user("bstaff@example.com", Role.BLOOD_BANK_STAFF, cls.bank)
        cls.admin = cls._user("admin@example.com", Role.ADMIN)
        cls.orphan = cls._user("orphan@example.com", Role.BLOOD_BANK_STAFF)

    @classmethod
    def _user(cls, email, role, organization=None):
        user = User.objects.create_user(
            email=email, password=PASSWORD, full_name=email.split("@")[0], role=role
        )
        if organization is not None:
            OrganizationMember.objects.create(
                user=user, organization=organization,
                membership_status=MembershipStatus.ACTIVE,
            )
        return user

    def test_search_with_no_inventory_explains_itself(self):
        response = self.client.get(reverse("core:home"))
        self.assertContains(response, "No inventory recorded yet")

    def test_a_search_that_matches_nothing_does_not_imply_unavailability(self):
        """"Nothing recorded" is not "none available". Asserted on short
        contiguous phrases, because the template wraps its sentences."""
        BloodGroup.objects.create(code="O-")
        response = self.client.get(reverse("core:home"), {"blood_group": "O-"})
        self.assertContains(response, "No blood bank has recorded stock matching")
        self.assertContains(response, "not that nothing is available")

    def test_a_blood_bank_with_no_stock_says_so(self):
        response = self.client.get(
            reverse("organizations:blood_bank_detail", args=[self.bank.pk])
        )
        self.assertContains(response, "has not recorded any stock yet")

    def test_each_dashboard_renders_with_nothing_on_it(self):
        for user, route in (
            (self.donor, "accounts:donor_dashboard"),
            (self.hospital_staff, "accounts:hospital_dashboard"),
            (self.bank_staff, "accounts:blood_bank_dashboard"),
            (self.admin, "accounts:admin_dashboard"),
        ):
            self.client.force_login(user)
            with self.subTest(route=route):
                response = self.client.get(reverse(route))
                self.assertEqual(response.status_code, 200)
            self.client.logout()

    def test_staff_with_no_organization_are_told_rather_than_crashed(self):
        """A plausible state: staff whose membership was revoked."""
        self.client.force_login(self.orphan)
        response = self.client.get(reverse("accounts:blood_bank_dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "not an active member")

    def test_an_empty_inventory_page_invites_a_first_row(self):
        self.client.force_login(self.bank_staff)
        response = self.client.get(reverse("inventory:manage", args=[self.bank.pk]))
        self.assertContains(response, "Add your first row")

    def test_an_empty_incoming_queue_says_nothing_is_waiting(self):
        self.client.force_login(self.bank_staff)
        response = self.client.get(reverse("requests:incoming", args=[self.bank.pk]))
        self.assertContains(response, "Nothing waiting on you")

    def test_an_empty_request_list_renders(self):
        self.client.force_login(self.donor)
        response = self.client.get(reverse("requests:list"))
        self.assertContains(response, "No requests yet")

    def test_the_request_form_renders_with_no_reference_data(self):
        """No blood groups or components seeded at all."""
        self.client.force_login(self.donor)
        response = self.client.get(reverse("requests:create"))
        self.assertEqual(response.status_code, 200)


class RoleRouteSweepTests(TestCase):
    """Every authenticated route, as every role, checking for 500s.

    A 403 is a pass here: it means authorization worked. The failure this looks
    for is a view that errors instead of deciding.
    """

    @classmethod
    def setUpTestData(cls):
        cls.group = BloodGroup.objects.create(code="O-")
        cls.component = BloodComponent.objects.create(name="Packed Red Cells")
        cls.bank = Organization.objects.create(
            name="Route Bank", org_type=OrgType.BLOOD_BANK, city="Hyderabad",
            latitude=17.38, longitude=78.49,
            verification_status=VerificationStatus.VERIFIED,
        )
        cls.hospital = Organization.objects.create(
            name="Route Hospital", org_type=OrgType.HOSPITAL, city="Hyderabad",
            verification_status=VerificationStatus.VERIFIED,
        )
        InventoryRecord.objects.create(
            organization=cls.bank, blood_group=cls.group,
            component=cls.component, recorded_quantity=7,
        )

        cls.users = {}
        for role in (Role.DONOR, Role.HOSPITAL_STAFF, Role.BLOOD_BANK_STAFF, Role.ADMIN):
            user = User.objects.create_user(
                email=f"{role}@example.com", password=PASSWORD,
                full_name=str(role), role=role,
            )
            organization = {
                Role.HOSPITAL_STAFF: cls.hospital,
                Role.BLOOD_BANK_STAFF: cls.bank,
            }.get(role)
            if organization is not None:
                OrganizationMember.objects.create(
                    user=user, organization=organization,
                    membership_status=MembershipStatus.ACTIVE,
                )
            cls.users[role] = user

        cls.blood_request = create_request(
            requester_user=cls.users[Role.DONOR],
            blood_group=cls.group, component=cls.component,
            requested_quantity=1, location="Sweep ward",
            fulfilling_organization=cls.bank,
        )

    def routes(self):
        return [
            ("accounts:dashboard", []),
            ("accounts:donor_dashboard", []),
            ("accounts:hospital_dashboard", []),
            ("accounts:blood_bank_dashboard", []),
            ("accounts:admin_dashboard", []),
            ("requests:list", []),
            ("requests:create", []),
            ("requests:incoming", [self.bank.pk]),
            ("requests:detail", [self.blood_request.reference]),
            ("inventory:manage", [self.bank.pk]),
            ("organizations:blood_bank_detail", [self.bank.pk]),
            ("organizations:blood_bank_map", []),
            ("core:home", []),
            ("assistant:ask", []),
        ]

    def test_no_route_errors_for_any_role(self):
        acceptable = {200, 302, 403, 404}
        for role, user in self.users.items():
            self.client.force_login(user)
            for name, args in self.routes():
                with self.subTest(role=role, route=name):
                    response = self.client.get(reverse(name, args=args))
                    self.assertIn(
                        response.status_code,
                        acceptable,
                        f"{name} returned {response.status_code} for {role}",
                    )
            self.client.logout()

    def test_no_route_errors_for_an_anonymous_visitor(self):
        acceptable = {200, 302, 403, 404}
        for name, args in self.routes():
            with self.subTest(route=name):
                response = self.client.get(reverse(name, args=args))
                self.assertIn(response.status_code, acceptable)

    def test_every_authenticated_route_refuses_an_anonymous_visitor(self):
        """Nothing behind a login may render for a stranger."""
        private = [
            ("accounts:dashboard", []),
            ("accounts:donor_dashboard", []),
            ("accounts:blood_bank_dashboard", []),
            ("accounts:admin_dashboard", []),
            ("requests:list", []),
            ("requests:create", []),
            ("requests:incoming", [self.bank.pk]),
            ("inventory:manage", [self.bank.pk]),
        ]
        for name, args in private:
            with self.subTest(route=name):
                response = self.client.get(reverse(name, args=args))
                self.assertIn(response.status_code, {302, 403})


class ResponsiveShellTests(TestCase):
    """The page shell, which every screen size depends on."""

    def test_the_viewport_meta_tag_is_present(self):
        response = self.client.get(reverse("core:home"))
        self.assertContains(response, 'name="viewport"')
        self.assertContains(response, "width=device-width")

    def test_a_narrow_screen_rule_exists(self):
        response = self.client.get(reverse("core:home"))
        self.assertContains(response, "max-width: 560px")

    def test_the_shell_carries_the_brand_and_the_assistant_link(self):
        response = self.client.get(reverse("core:home"))
        self.assertContains(response, reverse("assistant:ask"))
        self.assertContains(response, "Life")
