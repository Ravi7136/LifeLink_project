"""The blood bank side: the incoming queue and the three answers.

Day 6 closes the loop, so these tests check the loop rather than the parts: a
request raised by one role, answered by another, and visible to both with the
history to prove who did what.
"""

from django.test import TestCase
from django.urls import reverse

from apps.core.enums import RequestStatus
from apps.requests.selectors import open_incoming_count
from apps.requests.tests import RequestTestMixin


class IncomingQueueTests(RequestTestMixin, TestCase):
    def setUp(self):
        self.mine = self.raise_request(
            self.donor, fulfilling_organization=self.bank, location="Casualty"
        )
        self.theirs = self.raise_request(
            self.other_donor,
            fulfilling_organization=self.other_bank,
            location="Other casualty",
        )
        self.unrouted = self.raise_request(self.donor, location="Unrouted ward")

    def url(self, organization):
        return reverse("requests:incoming", args=[organization.pk])

    def test_staff_see_their_own_queue(self):
        self.client.force_login(self.bank_staff)
        response = self.client.get(self.url(self.bank))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.mine.reference)

    def test_queue_excludes_another_banks_requests(self):
        self.client.force_login(self.bank_staff)
        response = self.client.get(self.url(self.bank))
        self.assertNotContains(response, self.theirs.reference)
        self.assertNotContains(response, "Other casualty")

    def test_queue_excludes_unrouted_requests(self):
        """Nobody has been asked yet, so nobody should be answering it."""
        self.client.force_login(self.bank_staff)
        response = self.client.get(self.url(self.bank))
        self.assertNotContains(response, self.unrouted.reference)

    def test_staff_cannot_open_another_banks_queue(self):
        self.client.force_login(self.bank_staff)
        self.assertEqual(self.client.get(self.url(self.other_bank)).status_code, 403)

    def test_a_hospital_id_is_not_a_queue(self):
        self.client.force_login(self.bank_staff)
        self.assertEqual(self.client.get(self.url(self.hospital)).status_code, 404)

    def test_other_roles_cannot_open_a_queue(self):
        for user in (self.donor, self.hospital_staff, self.admin):
            self.client.force_login(user)
            with self.subTest(role=user.role):
                self.assertEqual(self.client.get(self.url(self.bank)).status_code, 403)
            self.client.logout()

    def test_open_count_ignores_other_banks(self):
        self.assertEqual(open_incoming_count(self.bank_staff), 1)
        self.assertEqual(open_incoming_count(self.other_bank_staff), 1)
        self.assertEqual(open_incoming_count(self.donor), 0)


class StaffActionTests(RequestTestMixin, TestCase):
    def setUp(self):
        self.blood_request = self.raise_request(
            self.donor, fulfilling_organization=self.bank
        )
        self.foreign = self.raise_request(
            self.other_donor, fulfilling_organization=self.other_bank
        )

    def act_url(self, blood_request, action):
        return reverse("requests:act", args=[blood_request.reference, action])

    def post(self, user, blood_request, action, **data):
        self.client.force_login(user)
        return self.client.post(self.act_url(blood_request, action), data)

    # -- the happy path ---------------------------------------------------

    def test_staff_acknowledge_a_request_routed_to_them(self):
        self.post(self.bank_staff, self.blood_request, "acknowledge", remarks="On it.")
        self.blood_request.refresh_from_db()
        self.assertEqual(self.blood_request.status, RequestStatus.ACKNOWLEDGED)
        latest = self.blood_request.status_history.last()
        self.assertEqual(latest.changed_by, self.bank_staff)
        self.assertEqual(latest.remarks, "On it.")

    def test_acknowledge_then_fulfil_walks_the_whole_loop(self):
        self.post(self.bank_staff, self.blood_request, "acknowledge")
        self.post(self.bank_staff, self.blood_request, "fulfil", remarks="Collected.")
        self.blood_request.refresh_from_db()
        self.assertEqual(self.blood_request.status, RequestStatus.FULFILLED)
        self.assertEqual(
            list(self.blood_request.status_history.values_list("new_status", flat=True)),
            [
                RequestStatus.SUBMITTED,
                RequestStatus.ACKNOWLEDGED,
                RequestStatus.FULFILLED,
            ],
        )

    def test_staff_can_decline(self):
        self.post(self.bank_staff, self.blood_request, "decline", remarks="No stock.")
        self.blood_request.refresh_from_db()
        self.assertEqual(self.blood_request.status, RequestStatus.DECLINED)

    # -- who may not answer -----------------------------------------------

    def test_another_banks_staff_cannot_answer(self):
        response = self.post(self.other_bank_staff, self.blood_request, "acknowledge")
        self.assertEqual(response.status_code, 404)
        self.blood_request.refresh_from_db()
        self.assertEqual(self.blood_request.status, RequestStatus.SUBMITTED)

    def test_the_requester_cannot_acknowledge_their_own_request(self):
        """Self-acknowledgement would let a requester fake a bank's answer."""
        response = self.post(self.donor, self.blood_request, "acknowledge")
        self.assertEqual(response.status_code, 403)
        self.blood_request.refresh_from_db()
        self.assertEqual(self.blood_request.status, RequestStatus.SUBMITTED)

    def test_hospital_staff_cannot_fulfil(self):
        response = self.post(self.hospital_staff, self.blood_request, "fulfil")
        self.assertEqual(response.status_code, 403)

    def test_an_administrator_does_not_answer_on_a_banks_behalf(self):
        response = self.post(self.admin, self.blood_request, "acknowledge")
        self.assertEqual(response.status_code, 403)

    def test_anonymous_is_redirected(self):
        response = self.client.post(self.act_url(self.blood_request, "acknowledge"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)

    # -- bad input --------------------------------------------------------

    def test_an_unknown_action_is_404(self):
        response = self.post(self.bank_staff, self.blood_request, "approve")
        self.assertEqual(response.status_code, 404)
        self.blood_request.refresh_from_db()
        self.assertEqual(self.blood_request.status, RequestStatus.SUBMITTED)

    def test_an_unknown_reference_is_404(self):
        self.client.force_login(self.bank_staff)
        response = self.client.post(
            reverse("requests:act", args=["LL-DEADBEEF", "acknowledge"])
        )
        self.assertEqual(response.status_code, 404)

    def test_get_cannot_change_a_status(self):
        self.client.force_login(self.bank_staff)
        response = self.client.get(self.act_url(self.blood_request, "acknowledge"))
        self.assertEqual(response.status_code, 405)
        self.blood_request.refresh_from_db()
        self.assertEqual(self.blood_request.status, RequestStatus.SUBMITTED)

    def test_an_illegal_move_is_refused_through_the_view(self):
        """submitted -> fulfilled skips acknowledgement. The transition table
        refuses it, and the request is left exactly as it was."""
        response = self.post(self.bank_staff, self.blood_request, "fulfil")
        self.blood_request.refresh_from_db()
        self.assertEqual(self.blood_request.status, RequestStatus.SUBMITTED)
        self.assertEqual(self.blood_request.status_history.count(), 1)
        self.assertEqual(response.status_code, 302)

    def test_a_cancelled_request_cannot_be_answered(self):
        self.client.force_login(self.donor)
        self.client.post(reverse("requests:cancel", args=[self.blood_request.reference]))
        self.client.logout()
        self.post(self.bank_staff, self.blood_request, "acknowledge")
        self.blood_request.refresh_from_db()
        self.assertEqual(self.blood_request.status, RequestStatus.CANCELLED)


class ButtonsMatchThePermissionsTests(RequestTestMixin, TestCase):
    """A button on screen must never be an action the service would refuse."""

    def setUp(self):
        self.blood_request = self.raise_request(
            self.donor, fulfilling_organization=self.bank
        )

    def detail_url(self):
        return reverse("requests:detail", args=[self.blood_request.reference])

    def test_answering_staff_are_offered_only_legal_moves(self):
        self.client.force_login(self.bank_staff)
        response = self.client.get(self.detail_url())
        actions = {a["action"] for a in response.context["staff_actions"]}
        # From submitted: acknowledge or decline. Fulfil must wait.
        self.assertEqual(actions, {"acknowledge", "decline"})

    def test_fulfil_appears_only_once_acknowledged(self):
        self.client.force_login(self.bank_staff)
        self.client.post(reverse("requests:act", args=[self.blood_request.reference, "acknowledge"]))
        response = self.client.get(self.detail_url())
        actions = {a["action"] for a in response.context["staff_actions"]}
        self.assertIn("fulfil", actions)
        self.assertNotIn("acknowledge", actions)

    def test_the_requester_is_offered_no_staff_actions(self):
        self.client.force_login(self.donor)
        response = self.client.get(self.detail_url())
        self.assertEqual(response.context["staff_actions"], [])
        self.assertTrue(response.context["can_cancel"])

    def test_another_banks_staff_are_offered_nothing_and_see_nothing(self):
        self.client.force_login(self.other_bank_staff)
        self.assertEqual(self.client.get(self.detail_url()).status_code, 404)

    def test_a_closed_request_offers_no_actions(self):
        self.client.force_login(self.bank_staff)
        self.client.post(reverse("requests:act", args=[self.blood_request.reference, "decline"]))
        response = self.client.get(self.detail_url())
        self.assertEqual(response.context["staff_actions"], [])
        self.assertFalse(response.context["can_cancel"])


class DashboardTests(RequestTestMixin, TestCase):
    def setUp(self):
        self.routed = self.raise_request(
            self.donor, fulfilling_organization=self.bank, location="Casualty"
        )
        self.hospital_request = self.raise_request(
            self.hospital_staff,
            requester_organization=self.hospital,
            fulfilling_organization=self.bank,
            location="Ward 9",
        )
        self.foreign = self.raise_request(
            self.other_donor,
            fulfilling_organization=self.other_bank,
            location="Elsewhere",
        )

    def test_blood_bank_dashboard_counts_only_its_own_queue(self):
        self.client.force_login(self.bank_staff)
        response = self.client.get(reverse("accounts:blood_bank_dashboard"))
        self.assertEqual(response.context["open_count"], 2)
        self.assertContains(response, self.routed.reference)
        self.assertNotContains(response, self.foreign.reference)

    def test_hospital_dashboard_shows_its_own_requests_only(self):
        self.client.force_login(self.hospital_staff)
        response = self.client.get(reverse("accounts:hospital_dashboard"))
        self.assertContains(response, self.hospital_request.reference)
        self.assertNotContains(response, self.foreign.reference)
        self.assertNotContains(response, self.routed.reference)

    def test_hospital_dashboard_refuses_to_call_acknowledged_an_allocation(self):
        self.client.force_login(self.hospital_staff)
        response = self.client.get(reverse("accounts:hospital_dashboard"))
        self.assertContains(response, "not an allocation")

    def test_blood_bank_dashboard_reports_stale_inventory(self):
        from datetime import timedelta

        from django.utils import timezone

        from apps.catalog.models import BloodComponent, BloodGroup
        from apps.inventory.models import InventoryRecord

        record = InventoryRecord.objects.create(
            organization=self.bank,
            blood_group=BloodGroup.objects.create(code="B+"),
            component=BloodComponent.objects.create(name="Platelets"),
            recorded_quantity=4,
        )
        InventoryRecord.objects.filter(pk=record.pk).update(
            last_updated_at=timezone.now() - timedelta(hours=72)
        )
        self.client.force_login(self.bank_staff)
        response = self.client.get(reverse("accounts:blood_bank_dashboard"))
        self.assertEqual(response.context["stale_count"], 1)
