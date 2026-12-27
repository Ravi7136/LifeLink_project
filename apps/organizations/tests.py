"""Public blood bank list and detail pages."""

from django.test import TestCase
from django.urls import reverse

from apps.catalog.models import BloodComponent, BloodGroup
from apps.core.enums import OrgType, VerificationStatus
from apps.inventory.models import InventoryRecord
from apps.organizations.models import Organization


class BloodBankListTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.verified = Organization.objects.create(
            name="Verified Bank", org_type=OrgType.BLOOD_BANK, city="Hyderabad",
            verification_status=VerificationStatus.VERIFIED,
        )
        cls.pending = Organization.objects.create(
            name="Pending Bank", org_type=OrgType.BLOOD_BANK, city="Hyderabad",
            verification_status=VerificationStatus.PENDING,
        )
        cls.pune = Organization.objects.create(
            name="Pune Bank", org_type=OrgType.BLOOD_BANK, city="Pune",
            verification_status=VerificationStatus.VERIFIED,
        )
        cls.hospital = Organization.objects.create(
            name="Some Hospital", org_type=OrgType.HOSPITAL, city="Hyderabad",
            verification_status=VerificationStatus.VERIFIED,
        )

    def test_list_needs_no_login(self):
        response = self.client.get(reverse("organizations:blood_bank_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Verified Bank")

    def test_list_hides_unverified_banks(self):
        response = self.client.get(reverse("organizations:blood_bank_list"))
        self.assertNotContains(response, "Pending Bank")

    def test_list_does_not_expose_hospitals(self):
        response = self.client.get(reverse("organizations:blood_bank_list"))
        self.assertNotContains(response, "Some Hospital")

    def test_city_filter_narrows_the_list(self):
        response = self.client.get(
            reverse("organizations:blood_bank_list"), {"city": "Pune"}
        )
        self.assertContains(response, "Pune Bank")
        self.assertNotContains(response, "Verified Bank")


class BloodBankDetailTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.group = BloodGroup.objects.create(code="O+")
        cls.zero_group = BloodGroup.objects.create(code="AB-")
        cls.component = BloodComponent.objects.create(name="Packed Red Cells")
        cls.bank = Organization.objects.create(
            name="Detail Bank", org_type=OrgType.BLOOD_BANK, city="Hyderabad",
            address="Nampally", contact_number="+91 40 1111 2222",
            latitude=17.38714, longitude=78.491684,
            verification_status=VerificationStatus.VERIFIED,
        )
        cls.pending = Organization.objects.create(
            name="Pending Bank", org_type=OrgType.BLOOD_BANK, city="Hyderabad",
            verification_status=VerificationStatus.PENDING,
        )
        cls.hospital = Organization.objects.create(
            name="Some Hospital", org_type=OrgType.HOSPITAL, city="Hyderabad",
            verification_status=VerificationStatus.VERIFIED,
        )
        InventoryRecord.objects.create(
            organization=cls.bank, blood_group=cls.group,
            component=cls.component, recorded_quantity=9,
        )
        InventoryRecord.objects.create(
            organization=cls.bank, blood_group=cls.zero_group,
            component=cls.component, recorded_quantity=0,
        )

    def url(self, org):
        return reverse("organizations:blood_bank_detail", args=[org.pk])

    def test_detail_needs_no_login(self):
        response = self.client.get(self.url(self.bank))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Detail Bank")

    def test_detail_shows_contact_details(self):
        response = self.client.get(self.url(self.bank))
        self.assertContains(response, "+91 40 1111 2222")
        self.assertContains(response, "Nampally")

    def test_detail_shows_quantity_with_age(self):
        response = self.client.get(self.url(self.bank))
        body = response.content.decode()
        self.assertIn("9 units", body)
        self.assertIn("ago", body)

    def test_detail_shows_zero_rows_rather_than_hiding_them(self):
        """"We hold none of this" is useful; omitting the row reads as
        "not stocked here", which is a different claim."""
        response = self.client.get(self.url(self.bank))
        self.assertContains(response, "AB-")
        self.assertContains(response, "0 units")

    def test_detail_carries_the_recorded_not_confirmed_disclaimer(self):
        response = self.client.get(self.url(self.bank))
        self.assertContains(response, "not a reservation")

    def test_unverified_bank_detail_is_404_not_403(self):
        """A 403 would confirm the record exists. A 404 tells a stranger
        nothing about which ids are real."""
        self.assertEqual(self.client.get(self.url(self.pending)).status_code, 404)

    def test_hospital_detail_is_not_reachable_through_this_url(self):
        self.assertEqual(self.client.get(self.url(self.hospital)).status_code, 404)

    def test_missing_organization_is_404(self):
        response = self.client.get(
            reverse("organizations:blood_bank_detail", args=[999999])
        )
        self.assertEqual(response.status_code, 404)
