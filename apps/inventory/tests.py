"""Public availability search.

The searches here are the demo spine, so the tests check the two things that
would quietly ruin it: showing data that should not be public, and showing a
quantity without its age (AD-11).
"""

from django.test import TestCase
from django.urls import reverse

from apps.catalog.models import BloodComponent, BloodGroup
from apps.core.enums import OrgType, VerificationStatus
from apps.inventory.models import InventoryRecord
from apps.inventory.selectors import search_availability
from apps.organizations.models import Organization


class SearchSelectorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.group_o_pos = BloodGroup.objects.create(code="O+")
        cls.group_a_neg = BloodGroup.objects.create(code="A-")
        cls.packed = BloodComponent.objects.create(name="Packed Red Cells")
        cls.platelets = BloodComponent.objects.create(name="Platelets")

        cls.verified = Organization.objects.create(
            name="Verified Bank", org_type=OrgType.BLOOD_BANK, city="Hyderabad",
            verification_status=VerificationStatus.VERIFIED,
        )
        cls.pending = Organization.objects.create(
            name="Pending Bank", org_type=OrgType.BLOOD_BANK, city="Hyderabad",
            verification_status=VerificationStatus.PENDING,
        )
        cls.hospital = Organization.objects.create(
            name="A Hospital", org_type=OrgType.HOSPITAL, city="Hyderabad",
            verification_status=VerificationStatus.VERIFIED,
        )
        cls.other_city = Organization.objects.create(
            name="Pune Bank", org_type=OrgType.BLOOD_BANK, city="Pune",
            verification_status=VerificationStatus.VERIFIED,
        )

        for org in (cls.verified, cls.pending, cls.hospital, cls.other_city):
            InventoryRecord.objects.create(
                organization=org, blood_group=cls.group_o_pos,
                component=cls.packed, recorded_quantity=5,
            )
        InventoryRecord.objects.create(
            organization=cls.verified, blood_group=cls.group_a_neg,
            component=cls.platelets, recorded_quantity=0,
        )

    def orgs_in(self, **criteria):
        return {r.organization.name for r in search_availability(**criteria)}

    def test_unverified_blood_bank_is_never_returned(self):
        self.assertNotIn("Pending Bank", self.orgs_in())

    def test_hospital_inventory_is_never_returned(self):
        self.assertNotIn("A Hospital", self.orgs_in())

    def test_verified_blood_banks_are_returned(self):
        self.assertEqual(self.orgs_in(), {"Verified Bank", "Pune Bank"})

    def test_city_filter_narrows_results(self):
        self.assertEqual(self.orgs_in(city="Pune"), {"Pune Bank"})

    def test_city_filter_is_case_insensitive_and_trimmed(self):
        self.assertEqual(self.orgs_in(city="  pune "), {"Pune Bank"})

    def test_blood_group_filter_narrows_results(self):
        self.assertEqual(len(search_availability(blood_group="A-")), 0)
        self.assertEqual(
            len(search_availability(blood_group="A-", include_zero=True)), 1
        )

    def test_zero_quantities_are_hidden_by_default(self):
        codes = {r.blood_group.code for r in search_availability()}
        self.assertNotIn("A-", codes)

    def test_zero_quantities_appear_when_asked_for(self):
        codes = {r.blood_group.code for r in search_availability(include_zero=True)}
        self.assertIn("A-", codes)

    def test_component_filter_narrows_results(self):
        results = search_availability(component="Platelets", include_zero=True)
        self.assertEqual({r.component.name for r in results}, {"Platelets"})


class SearchPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.group = BloodGroup.objects.create(code="O+")
        cls.component = BloodComponent.objects.create(name="Packed Red Cells")
        cls.bank = Organization.objects.create(
            name="Public Bank", org_type=OrgType.BLOOD_BANK, city="Hyderabad",
            verification_status=VerificationStatus.VERIFIED,
        )
        cls.hidden = Organization.objects.create(
            name="Hidden Bank", org_type=OrgType.BLOOD_BANK, city="Hyderabad",
            verification_status=VerificationStatus.PENDING,
        )
        for org in (cls.bank, cls.hidden):
            InventoryRecord.objects.create(
                organization=org, blood_group=cls.group,
                component=cls.component, recorded_quantity=7,
            )

    def test_search_page_needs_no_login(self):
        response = self.client.get(reverse("core:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Public Bank")

    def test_search_page_hides_unverified_banks(self):
        response = self.client.get(reverse("core:home"))
        self.assertNotContains(response, "Hidden Bank")

    def test_every_quantity_is_shown_with_its_age(self):
        """AD-11: a quantity with no timestamp beside it is the failure this
        project exists to avoid."""
        response = self.client.get(reverse("core:home"))
        body = response.content.decode()
        self.assertIn("7 units", body)
        self.assertIn("ago", body)

    def test_page_carries_the_recorded_not_confirmed_disclaimer(self):
        response = self.client.get(reverse("core:home"))
        self.assertContains(response, "not")
        self.assertContains(response, "confirmed availability")

    def test_city_query_string_filters_the_page(self):
        response = self.client.get(reverse("core:home"), {"city": "Pune"})
        self.assertNotContains(response, "Public Bank")

    def test_invalid_query_string_does_not_error(self):
        """A public URL anyone can edit must not 500 on nonsense input."""
        response = self.client.get(
            reverse("core:home"), {"blood_group": "NOT-A-GROUP"}
        )
        self.assertEqual(response.status_code, 200)

    def test_htmx_fragment_returns_rows_without_a_full_page(self):
        response = self.client.get(reverse("inventory:search_results"))
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn("Public Bank", body)
        self.assertNotIn("<html", body)

    def test_fragment_pushes_the_search_page_url_not_its_own(self):
        """A reload after an htmx search must land on the real page."""
        response = self.client.get(
            reverse("inventory:search_results"), {"city": "Hyderabad"}
        )
        pushed = response["HX-Push-Url"]
        self.assertTrue(pushed.startswith(reverse("core:home")))
        self.assertIn("city=Hyderabad", pushed)
        self.assertNotIn("results", pushed)

    def test_fragment_and_page_agree_on_results(self):
        criteria = {"blood_group": "O+"}
        page = self.client.get(reverse("core:home"), criteria).content.decode()
        fragment = self.client.get(
            reverse("inventory:search_results"), criteria
        ).content.decode()
        self.assertIn("Public Bank", page)
        self.assertIn("Public Bank", fragment)
