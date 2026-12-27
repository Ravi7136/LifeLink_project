"""Staff inventory management.

The interesting tests here are the negative ones. A blood bank employee is a
legitimate, logged-in user with a real reason to be on this page - which makes
"can they reach the next blood bank's rows" the question that matters.
"""

from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.catalog.models import BloodComponent, BloodGroup
from apps.core.enums import MembershipStatus, OrgType, Role, VerificationStatus
from apps.inventory.models import InventoryRecord
from apps.inventory.services import record_quantity, row_for_organization
from apps.organizations.models import Organization, OrganizationMember

PASSWORD = "a-str0ng-demo-passphrase"


class InventoryManagementTests(TestCase):
    def setUp(self):
        self.group = BloodGroup.objects.create(code="O+")
        self.other_group = BloodGroup.objects.create(code="B-")
        self.component = BloodComponent.objects.create(name="Packed Red Cells")

        self.bank_a = Organization.objects.create(
            name="Bank A", org_type=OrgType.BLOOD_BANK, city="Hyderabad",
            verification_status=VerificationStatus.VERIFIED,
        )
        self.bank_b = Organization.objects.create(
            name="Bank B", org_type=OrgType.BLOOD_BANK, city="Pune",
            verification_status=VerificationStatus.VERIFIED,
        )
        self.hospital = Organization.objects.create(
            name="A Hospital", org_type=OrgType.HOSPITAL, city="Hyderabad",
            verification_status=VerificationStatus.VERIFIED,
        )

        self.staff_a = self._staff("a@example.com", self.bank_a)
        self.staff_b = self._staff("b@example.com", self.bank_b)
        self.donor = User.objects.create_user(
            email="donor@example.com", password=PASSWORD,
            full_name="Donor", role=Role.DONOR,
        )

        self.row_a = InventoryRecord.objects.create(
            organization=self.bank_a, blood_group=self.group,
            component=self.component, recorded_quantity=5,
        )
        self.row_b = InventoryRecord.objects.create(
            organization=self.bank_b, blood_group=self.group,
            component=self.component, recorded_quantity=9,
        )

    def _staff(self, email, organization):
        user = User.objects.create_user(
            email=email, password=PASSWORD,
            full_name=email.split("@")[0], role=Role.BLOOD_BANK_STAFF,
        )
        OrganizationMember.objects.create(
            user=user, organization=organization,
            membership_status=MembershipStatus.ACTIVE,
        )
        return user

    # -- access -----------------------------------------------------------

    def test_anonymous_is_redirected_to_login(self):
        response = self.client.get(reverse("inventory:manage", args=[self.bank_a.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)

    def test_donor_cannot_reach_inventory_management(self):
        self.client.force_login(self.donor)
        response = self.client.get(reverse("inventory:manage", args=[self.bank_a.pk]))
        self.assertEqual(response.status_code, 403)

    def test_staff_reach_their_own_blood_bank(self):
        self.client.force_login(self.staff_a)
        response = self.client.get(reverse("inventory:manage", args=[self.bank_a.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Bank A")
        # Their own rows render, editable, with the age beside each quantity.
        self.assertContains(response, f'id="row-{self.row_a.pk}"')
        self.assertContains(response, "Packed Red Cells")
        self.assertContains(response, 'name="recorded_quantity"')
        self.assertContains(response, "ago")

    def test_management_page_shows_only_this_banks_rows(self):
        self.client.force_login(self.staff_a)
        response = self.client.get(reverse("inventory:manage", args=[self.bank_a.pk]))
        self.assertNotContains(response, f'id="row-{self.row_b.pk}"')

    def test_staff_cannot_reach_another_blood_bank(self):
        self.client.force_login(self.staff_a)
        response = self.client.get(reverse("inventory:manage", args=[self.bank_b.pk]))
        self.assertEqual(response.status_code, 403)

    def test_hospital_id_is_not_a_blood_bank_management_url(self):
        self.client.force_login(self.staff_a)
        response = self.client.get(reverse("inventory:manage", args=[self.hospital.pk]))
        self.assertEqual(response.status_code, 404)

    # -- the cross-organization row attack --------------------------------

    def test_staff_cannot_update_another_banks_row_via_their_own_org_url(self):
        """The organization in the URL is membership-checked; the row id is not.
        Pairing them is what stops staff at Bank A editing Bank B's figures."""
        self.client.force_login(self.staff_a)
        response = self.client.post(
            reverse("inventory:update_row", args=[self.bank_a.pk, self.row_b.pk]),
            {"recorded_quantity": 999},
        )
        self.assertEqual(response.status_code, 403)
        self.row_b.refresh_from_db()
        self.assertEqual(self.row_b.recorded_quantity, 9)

    def test_staff_cannot_delete_another_banks_row(self):
        self.client.force_login(self.staff_a)
        response = self.client.post(
            reverse("inventory:remove_row", args=[self.bank_a.pk, self.row_b.pk])
        )
        self.assertEqual(response.status_code, 403)
        self.assertTrue(InventoryRecord.objects.filter(pk=self.row_b.pk).exists())

    def test_service_refuses_a_foreign_row(self):
        with self.assertRaises(PermissionDenied):
            row_for_organization(self.row_b.pk, self.bank_a)

    def test_service_refuses_a_missing_row(self):
        with self.assertRaises(PermissionDenied):
            row_for_organization(999999, self.bank_a)

    # -- updating ---------------------------------------------------------

    def test_staff_update_their_own_row(self):
        self.client.force_login(self.staff_a)
        self.client.post(
            reverse("inventory:update_row", args=[self.bank_a.pk, self.row_a.pk]),
            {"recorded_quantity": 42},
        )
        self.row_a.refresh_from_db()
        self.assertEqual(self.row_a.recorded_quantity, 42)
        self.assertEqual(self.row_a.updated_by, self.staff_a)

    def test_update_is_rejected_when_negative(self):
        self.client.force_login(self.staff_a)
        self.client.post(
            reverse("inventory:update_row", args=[self.bank_a.pk, self.row_a.pk]),
            {"recorded_quantity": -5},
        )
        self.row_a.refresh_from_db()
        self.assertEqual(self.row_a.recorded_quantity, 5)

    def test_get_is_not_allowed_to_change_data(self):
        self.client.force_login(self.staff_a)
        response = self.client.get(
            reverse("inventory:update_row", args=[self.bank_a.pk, self.row_a.pk])
        )
        self.assertEqual(response.status_code, 405)

    def test_htmx_update_returns_only_the_row_fragment(self):
        self.client.force_login(self.staff_a)
        response = self.client.post(
            reverse("inventory:update_row", args=[self.bank_a.pk, self.row_a.pk]),
            {"recorded_quantity": 7},
            headers={"hx-request": "true"},
        )
        body = response.content.decode()
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("<html", body)
        self.assertIn(f'id="row-{self.row_a.pk}"', body)
        self.assertIn("ago", body)

    # -- the "still accurate" behaviour -----------------------------------

    def test_resaving_the_same_number_clears_the_stale_badge(self):
        """AD-11: re-recording an unchanged figure is a real act - it is how a
        blood bank says the number is still good."""
        InventoryRecord.objects.filter(pk=self.row_a.pk).update(
            last_updated_at=timezone.now() - timedelta(hours=72)
        )
        self.row_a.refresh_from_db()
        self.assertTrue(self.row_a.is_stale)

        self.client.force_login(self.staff_a)
        self.client.post(
            reverse("inventory:update_row", args=[self.bank_a.pk, self.row_a.pk]),
            {"recorded_quantity": self.row_a.recorded_quantity},
        )
        self.row_a.refresh_from_db()
        self.assertFalse(self.row_a.is_stale)

    # -- adding and removing ----------------------------------------------

    def test_add_creates_a_row_for_the_url_organization(self):
        self.client.force_login(self.staff_a)
        self.client.post(
            reverse("inventory:add_row", args=[self.bank_a.pk]),
            {
                "blood_group": self.other_group.pk,
                "component": self.component.pk,
                "recorded_quantity": 4,
            },
        )
        record = InventoryRecord.objects.get(
            organization=self.bank_a, blood_group=self.other_group
        )
        self.assertEqual(record.recorded_quantity, 4)
        self.assertEqual(record.updated_by, self.staff_a)

    def test_adding_an_existing_pair_replaces_rather_than_duplicates(self):
        self.client.force_login(self.staff_a)
        self.client.post(
            reverse("inventory:add_row", args=[self.bank_a.pk]),
            {
                "blood_group": self.group.pk,
                "component": self.component.pk,
                "recorded_quantity": 30,
            },
        )
        rows = InventoryRecord.objects.filter(
            organization=self.bank_a, blood_group=self.group, component=self.component
        )
        self.assertEqual(rows.count(), 1)
        self.assertEqual(rows.get().recorded_quantity, 30)

    def test_staff_remove_their_own_row(self):
        self.client.force_login(self.staff_a)
        self.client.post(
            reverse("inventory:remove_row", args=[self.bank_a.pk, self.row_a.pk])
        )
        self.assertFalse(InventoryRecord.objects.filter(pk=self.row_a.pk).exists())

    # -- the public consequence -------------------------------------------

    def test_a_staff_update_changes_what_the_public_page_shows(self):
        """The whole point of the dashboard: the public page is downstream."""
        self.client.force_login(self.staff_a)
        self.client.post(
            reverse("inventory:update_row", args=[self.bank_a.pk, self.row_a.pk]),
            {"recorded_quantity": 23},
        )
        self.client.logout()
        response = self.client.get(reverse("core:home"))
        self.assertContains(response, "23 units")


class ServiceTests(TestCase):
    def setUp(self):
        self.group = BloodGroup.objects.create(code="O+")
        self.component = BloodComponent.objects.create(name="Platelets")
        self.bank = Organization.objects.create(
            name="Service Bank", org_type=OrgType.BLOOD_BANK, city="Hyderabad",
            verification_status=VerificationStatus.VERIFIED,
        )

    def test_negative_quantity_is_refused_at_the_service_layer(self):
        with self.assertRaises(ValueError):
            record_quantity(
                organization=self.bank, blood_group=self.group,
                component=self.component, quantity=-1, user=None,
            )

    def test_zero_is_a_valid_recorded_quantity(self):
        record = record_quantity(
            organization=self.bank, blood_group=self.group,
            component=self.component, quantity=0, user=None,
        )
        self.assertEqual(record.recorded_quantity, 0)
