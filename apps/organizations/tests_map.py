"""The blood bank map.

The map is Priority 2 work and the first thing that would have been cut, so its
tests concentrate on the two things that would make it a liability rather than a
feature: geocoding at render time (AD-13), and a page that becomes useless when
the tile service cannot be reached.
"""

from __future__ import annotations

import json

from django.test import TestCase
from django.urls import reverse

from apps.core.enums import OrgType, VerificationStatus
from apps.organizations.models import Organization


class BloodBankMapTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.mapped = Organization.objects.create(
            name="Mapped Bank", org_type=OrgType.BLOOD_BANK, city="Hyderabad",
            address="Nampally", contact_number="+91 40 1111 2222",
            latitude=17.387140, longitude=78.491684,
            verification_status=VerificationStatus.VERIFIED,
        )
        cls.unmapped = Organization.objects.create(
            name="Coordinateless Bank", org_type=OrgType.BLOOD_BANK,
            city="Pune", verification_status=VerificationStatus.VERIFIED,
        )
        cls.pending = Organization.objects.create(
            name="Pending Bank", org_type=OrgType.BLOOD_BANK, city="Hyderabad",
            latitude=17.4, longitude=78.4,
            verification_status=VerificationStatus.PENDING,
        )
        cls.hospital = Organization.objects.create(
            name="Some Hospital", org_type=OrgType.HOSPITAL, city="Hyderabad",
            latitude=17.41, longitude=78.43,
            verification_status=VerificationStatus.VERIFIED,
        )

    def get(self):
        return self.client.get(reverse("organizations:blood_bank_map"))

    def markers(self, response):
        return response.context["markers"]

    def test_the_map_needs_no_login(self):
        self.assertEqual(self.get().status_code, 200)

    def test_a_bank_with_coordinates_becomes_a_marker(self):
        names = {m["name"] for m in self.markers(self.get())}
        self.assertEqual(names, {"Mapped Bank"})

    def test_a_bank_without_coordinates_is_not_a_marker(self):
        names = {m["name"] for m in self.markers(self.get())}
        self.assertNotIn("Coordinateless Bank", names)

    def test_an_unverified_bank_is_not_on_the_map(self):
        """The same exclusion as every other public surface."""
        response = self.get()
        self.assertNotIn("Pending Bank", {m["name"] for m in self.markers(response)})
        self.assertNotContains(response, "Pending Bank")

    def test_a_hospital_is_not_on_the_blood_bank_map(self):
        response = self.get()
        self.assertNotIn("Some Hospital", {m["name"] for m in self.markers(response)})
        self.assertNotContains(response, "Some Hospital")

    def test_a_bank_with_no_coordinates_is_still_listed_and_counted(self):
        """Being unmappable must not make a blood bank invisible."""
        response = self.get()
        self.assertContains(response, "Coordinateless Bank")
        self.assertEqual(response.context["unmapped_count"], 1)
        self.assertContains(response, "No coordinates")

    def test_marker_data_is_valid_json_in_a_json_script_block(self):
        response = self.get()
        body = response.content.decode()
        self.assertIn('id="marker-data"', body)
        start = body.index('id="marker-data"')
        payload = body[body.index(">", start) + 1 : body.index("</script>", start)]
        markers = json.loads(payload)
        self.assertEqual(markers[0]["name"], "Mapped Bank")
        self.assertAlmostEqual(markers[0]["lat"], 17.387140, places=5)

    def test_rendering_the_map_costs_the_same_however_many_markers(self):
        """AD-13: coordinates are written once, at write time, so drawing the
        map is a plain read. Pinning the query count is how that stays true -
        a per-marker lookup here would be the first step back towards doing
        work at render time."""
        with self.assertNumQueries(1):
            self.get()

        for i in range(12):
            Organization.objects.create(
                name=f"Extra Bank {i}", org_type=OrgType.BLOOD_BANK,
                city="Hyderabad", latitude=17.4 + i / 100, longitude=78.4,
                verification_status=VerificationStatus.VERIFIED,
            )

        with self.assertNumQueries(1):
            response = self.get()
        self.assertEqual(len(self.markers(response)), 13)

    def test_the_page_lists_every_bank_without_javascript(self):
        """Requirements 6.5 is satisfied by the list alone, so the list is
        server-rendered rather than drawn by the map script."""
        response = self.get()
        self.assertContains(response, "Mapped Bank")
        self.assertContains(response, "+91 40 1111 2222")
        self.assertContains(response, "All verified blood banks")

    def test_the_page_explains_itself_when_tiles_cannot_load(self):
        response = self.get()
        self.assertContains(response, "could not be reached")
        self.assertContains(response, "listed below")

    def test_openstreetmap_attribution_is_present(self):
        """Required by the OSM tile usage policy. Not optional, not cosmetic."""
        response = self.get()
        self.assertContains(response, "openstreetmap.org/copyright")
        self.assertContains(response, "OpenStreetMap")

    def test_markers_link_to_the_blood_bank_detail_page(self):
        marker = self.markers(self.get())[0]
        self.assertEqual(
            marker["url"],
            reverse("organizations:blood_bank_detail", args=[self.mapped.pk]),
        )

    def test_an_empty_map_does_not_error(self):
        Organization.objects.all().delete()
        response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["markers"], [])
        self.assertContains(response, "No verified blood banks yet")
