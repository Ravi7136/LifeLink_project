"""Blood requests: creation, visibility and status history.

A request carries a patient's location and clinical need, so the tests that
matter most are the ones asserting who cannot see it. References are short, so
"guess a reference" is a real attack and is tested directly.
"""

from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.catalog.models import BloodComponent, BloodGroup
from apps.core.enums import (
    MembershipStatus,
    OrgType,
    RequestStatus,
    Role,
    VerificationStatus,
    can_transition,
)
from apps.organizations.models import Organization, OrganizationMember
from apps.requests.models import BloodRequest, RequestStatusHistory
from apps.requests.selectors import requests_visible_to
from apps.requests.services import (
    IllegalTransition,
    cancel_request,
    change_status,
    create_request,
)

PASSWORD = "a-str0ng-demo-passphrase"


class RequestTestMixin:
    @classmethod
    def setUpTestData(cls):
        cls.group = BloodGroup.objects.create(code="O+")
        cls.component = BloodComponent.objects.create(name="Packed Red Cells")

        cls.bank = Organization.objects.create(
            name="Answering Bank", org_type=OrgType.BLOOD_BANK, city="Hyderabad",
            verification_status=VerificationStatus.VERIFIED,
        )
        cls.other_bank = Organization.objects.create(
            name="Other Bank", org_type=OrgType.BLOOD_BANK, city="Pune",
            verification_status=VerificationStatus.VERIFIED,
        )
        cls.hospital = Organization.objects.create(
            name="Asking Hospital", org_type=OrgType.HOSPITAL, city="Hyderabad",
            verification_status=VerificationStatus.VERIFIED,
        )
        cls.other_hospital = Organization.objects.create(
            name="Other Hospital", org_type=OrgType.HOSPITAL, city="Pune",
            verification_status=VerificationStatus.VERIFIED,
        )

        cls.donor = cls._user("donor@example.com", Role.DONOR)
        cls.other_donor = cls._user("donor2@example.com", Role.DONOR)
        cls.hospital_staff = cls._user(
            "hstaff@example.com", Role.HOSPITAL_STAFF, cls.hospital
        )
        cls.other_hospital_staff = cls._user(
            "hstaff2@example.com", Role.HOSPITAL_STAFF, cls.other_hospital
        )
        cls.bank_staff = cls._user("bstaff@example.com", Role.BLOOD_BANK_STAFF, cls.bank)
        cls.other_bank_staff = cls._user(
            "bstaff2@example.com", Role.BLOOD_BANK_STAFF, cls.other_bank
        )
        cls.admin = cls._user("admin@example.com", Role.ADMIN)

    @classmethod
    def _user(cls, email, role, organization=None):
        user = User.objects.create_user(
            email=email, password=PASSWORD,
            full_name=email.split("@")[0], role=role,
        )
        if organization is not None:
            OrganizationMember.objects.create(
                user=user, organization=organization,
                membership_status=MembershipStatus.ACTIVE,
            )
        return user

    def raise_request(self, user, **overrides):
        kwargs = {
            "requester_user": user,
            "blood_group": self.group,
            "component": self.component,
            "requested_quantity": 2,
            "location": "Ward 4",
        }
        kwargs.update(overrides)
        return create_request(**kwargs)


class CreationTests(RequestTestMixin, TestCase):
    def test_a_request_opens_its_own_history(self):
        """AD-12: there is no such thing as a request with no history."""
        blood_request = self.raise_request(self.donor)
        history = blood_request.status_history.get()
        self.assertEqual(history.previous_status, "")
        self.assertEqual(history.new_status, RequestStatus.SUBMITTED)
        self.assertEqual(history.changed_by, self.donor)

    def test_an_individual_request_has_no_requester_organization(self):
        """AD-16: NULL requester_organization means an individual patient."""
        blood_request = self.raise_request(self.donor)
        self.assertIsNone(blood_request.requester_organization)

    def test_an_unrouted_request_has_no_fulfiller(self):
        blood_request = self.raise_request(self.donor)
        self.assertIsNone(blood_request.fulfilling_organization)

    def test_requester_and_fulfiller_are_recorded_separately(self):
        blood_request = self.raise_request(
            self.hospital_staff,
            requester_organization=self.hospital,
            fulfilling_organization=self.bank,
        )
        self.assertEqual(blood_request.requester_organization, self.hospital)
        self.assertEqual(blood_request.fulfilling_organization, self.bank)
        self.assertNotEqual(
            blood_request.requester_organization_id,
            blood_request.fulfilling_organization_id,
        )

    def test_references_are_unique(self):
        references = {self.raise_request(self.donor).reference for _ in range(10)}
        self.assertEqual(len(references), 10)

    def test_a_reference_is_not_derived_from_the_row_id(self):
        """A reference computed from the primary key would make every other
        request guessable by counting. Checked deterministically: the reference
        must not be the row id in the format the reference uses."""
        for blood_request in (self.raise_request(self.donor) for _ in range(5)):
            with self.subTest(reference=blood_request.reference):
                self.assertRegex(blood_request.reference, r"^LL-[0-9A-F]{8}$")
                self.assertNotEqual(
                    blood_request.reference, f"LL-{blood_request.pk:08X}"
                )

    def test_staff_cannot_raise_on_behalf_of_a_foreign_organization(self):
        with self.assertRaises(PermissionDenied):
            self.raise_request(
                self.hospital_staff, requester_organization=self.other_hospital
            )

    def test_a_request_cannot_be_routed_to_a_hospital(self):
        with self.assertRaises(ValidationError):
            self.raise_request(self.donor, fulfilling_organization=self.hospital)

    def test_zero_units_is_refused(self):
        with self.assertRaises(ValidationError):
            self.raise_request(self.donor, requested_quantity=0)


class VisibilityTests(RequestTestMixin, TestCase):
    def setUp(self):
        self.own = self.raise_request(self.donor, location="Donor ward")
        self.foreign = self.raise_request(self.other_donor, location="Someone else")
        self.hospital_request = self.raise_request(
            self.hospital_staff,
            requester_organization=self.hospital,
            fulfilling_organization=self.bank,
        )

    def visible(self, user):
        return set(requests_visible_to(user).values_list("reference", flat=True))

    def test_a_donor_sees_only_their_own(self):
        self.assertEqual(self.visible(self.donor), {self.own.reference})

    def test_a_donor_never_sees_another_donors_request(self):
        self.assertNotIn(self.foreign.reference, self.visible(self.donor))

    def test_hospital_staff_see_their_hospitals_requests(self):
        self.assertIn(self.hospital_request.reference, self.visible(self.hospital_staff))

    def test_hospital_staff_do_not_see_another_hospitals_requests(self):
        self.assertNotIn(
            self.hospital_request.reference, self.visible(self.other_hospital_staff)
        )

    def test_blood_bank_staff_see_requests_routed_to_them(self):
        self.assertIn(self.hospital_request.reference, self.visible(self.bank_staff))

    def test_blood_bank_staff_do_not_see_requests_routed_elsewhere(self):
        self.assertNotIn(
            self.hospital_request.reference, self.visible(self.other_bank_staff)
        )

    def test_blood_bank_staff_do_not_see_unrouted_requests(self):
        self.assertNotIn(self.own.reference, self.visible(self.bank_staff))

    def test_an_administrator_sees_everything(self):
        self.assertEqual(len(self.visible(self.admin)), 3)

    def test_an_anonymous_user_sees_nothing(self):
        from django.contrib.auth.models import AnonymousUser

        self.assertEqual(requests_visible_to(AnonymousUser()).count(), 0)


class DetailPageTests(RequestTestMixin, TestCase):
    def setUp(self):
        self.own = self.raise_request(self.donor, location="Donor ward")
        self.foreign = self.raise_request(self.other_donor, location="Private ward")

    def url(self, blood_request):
        return reverse("requests:detail", args=[blood_request.reference])

    def test_owner_sees_their_request(self):
        self.client.force_login(self.donor)
        response = self.client.get(self.url(self.own))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.own.reference)

    def test_guessing_another_reference_gives_404_not_403(self):
        """404, because 403 would confirm the reference is real."""
        self.client.force_login(self.donor)
        self.assertEqual(self.client.get(self.url(self.foreign)).status_code, 404)

    def test_another_users_location_never_appears(self):
        self.client.force_login(self.donor)
        response = self.client.get(self.url(self.own))
        self.assertNotContains(response, "Private ward")

    def test_anonymous_is_sent_to_login(self):
        response = self.client.get(self.url(self.own))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)

    def test_detail_page_does_not_claim_a_reservation(self):
        """AD-11: a submitted request is never rendered as an allocation."""
        self.client.force_login(self.donor)
        response = self.client.get(self.url(self.own))
        self.assertContains(response, "not a reservation")

    def test_list_shows_only_what_the_user_may_see(self):
        self.client.force_login(self.donor)
        response = self.client.get(reverse("requests:list"))
        self.assertContains(response, self.own.reference)
        self.assertNotContains(response, self.foreign.reference)


class CreateViewTests(RequestTestMixin, TestCase):
    def test_blood_bank_staff_cannot_raise_requests(self):
        self.client.force_login(self.bank_staff)
        self.assertEqual(
            self.client.get(reverse("requests:create")).status_code, 403
        )

    def test_a_donor_can_raise_one_through_the_form(self):
        self.client.force_login(self.donor)
        response = self.client.post(
            reverse("requests:create"),
            {
                "blood_group": self.group.pk,
                "component": self.component.pk,
                "requested_quantity": 3,
                "location": "Casualty",
                "fulfilling_organization": self.bank.pk,
            },
        )
        blood_request = BloodRequest.objects.get(requester_user=self.donor)
        self.assertEqual(blood_request.requested_quantity, 3)
        self.assertEqual(blood_request.fulfilling_organization, self.bank)
        self.assertRedirects(response, reverse("requests:detail", args=[blood_request.reference]))

    def test_a_past_required_by_date_is_refused(self):
        self.client.force_login(self.donor)
        self.client.post(
            reverse("requests:create"),
            {
                "blood_group": self.group.pk,
                "component": self.component.pk,
                "requested_quantity": 1,
                "location": "Casualty",
                "required_by": (timezone.localdate() - timedelta(days=1)).isoformat(),
            },
        )
        self.assertFalse(BloodRequest.objects.filter(requester_user=self.donor).exists())

    def test_hospital_staff_must_name_one_of_their_hospitals(self):
        self.client.force_login(self.hospital_staff)
        self.client.post(
            reverse("requests:create"),
            {
                "blood_group": self.group.pk,
                "component": self.component.pk,
                "requested_quantity": 1,
                "location": "Ward 2",
            },
        )
        self.assertFalse(
            BloodRequest.objects.filter(requester_user=self.hospital_staff).exists()
        )

    def test_a_foreign_hospital_is_not_an_offered_choice(self):
        self.client.force_login(self.hospital_staff)
        response = self.client.get(reverse("requests:create"))
        self.assertContains(response, "Asking Hospital")
        self.assertNotContains(response, "Other Hospital")


class TransitionTests(RequestTestMixin, TestCase):
    def setUp(self):
        self.blood_request = self.raise_request(
            self.donor, fulfilling_organization=self.bank
        )

    def test_the_transition_table_is_the_authority(self):
        self.assertTrue(can_transition(RequestStatus.SUBMITTED, RequestStatus.ACKNOWLEDGED))
        self.assertFalse(can_transition(RequestStatus.SUBMITTED, RequestStatus.FULFILLED))
        self.assertFalse(can_transition(RequestStatus.FULFILLED, RequestStatus.SUBMITTED))

    def test_a_legal_move_writes_status_and_history_together(self):
        change_status(
            blood_request=self.blood_request,
            new_status=RequestStatus.ACKNOWLEDGED,
            user=self.bank_staff,
            remarks="We have stock.",
        )
        self.blood_request.refresh_from_db()
        self.assertEqual(self.blood_request.status, RequestStatus.ACKNOWLEDGED)
        latest = self.blood_request.status_history.last()
        self.assertEqual(latest.previous_status, RequestStatus.SUBMITTED)
        self.assertEqual(latest.new_status, RequestStatus.ACKNOWLEDGED)
        self.assertEqual(latest.changed_by, self.bank_staff)
        self.assertEqual(latest.remarks, "We have stock.")

    def test_skipping_acknowledgement_is_refused(self):
        with self.assertRaises(IllegalTransition):
            change_status(
                blood_request=self.blood_request,
                new_status=RequestStatus.FULFILLED,
                user=self.bank_staff,
            )

    def test_a_refused_move_writes_no_history_at_all(self):
        """The transaction guarantee: a rejected change leaves no trace."""
        before = RequestStatusHistory.objects.count()
        with self.assertRaises(IllegalTransition):
            change_status(
                blood_request=self.blood_request,
                new_status=RequestStatus.FULFILLED,
                user=self.bank_staff,
            )
        self.blood_request.refresh_from_db()
        self.assertEqual(self.blood_request.status, RequestStatus.SUBMITTED)
        self.assertEqual(RequestStatusHistory.objects.count(), before)

    def test_a_terminal_status_cannot_be_reopened(self):
        change_status(
            blood_request=self.blood_request,
            new_status=RequestStatus.CANCELLED,
            user=self.donor,
        )
        for target in (RequestStatus.ACKNOWLEDGED, RequestStatus.FULFILLED):
            with self.subTest(target=target):
                with self.assertRaises(IllegalTransition):
                    change_status(
                        blood_request=self.blood_request,
                        new_status=target,
                        user=self.bank_staff,
                    )

    def test_answering_an_unrouted_request_records_the_fulfiller(self):
        unrouted = self.raise_request(self.donor)
        self.assertIsNone(unrouted.fulfilling_organization)
        change_status(
            blood_request=unrouted,
            new_status=RequestStatus.ACKNOWLEDGED,
            user=self.bank_staff,
            fulfilling_organization=self.bank,
        )
        unrouted.refresh_from_db()
        self.assertEqual(unrouted.fulfilling_organization, self.bank)

    def test_the_fulfiller_is_not_overwritten_once_set(self):
        change_status(
            blood_request=self.blood_request,
            new_status=RequestStatus.ACKNOWLEDGED,
            user=self.other_bank_staff,
            fulfilling_organization=self.other_bank,
        )
        self.blood_request.refresh_from_db()
        self.assertEqual(self.blood_request.fulfilling_organization, self.bank)

    def test_history_accumulates_rather_than_being_replaced(self):
        change_status(
            blood_request=self.blood_request,
            new_status=RequestStatus.ACKNOWLEDGED,
            user=self.bank_staff,
        )
        change_status(
            blood_request=self.blood_request,
            new_status=RequestStatus.FULFILLED,
            user=self.bank_staff,
        )
        statuses = list(
            self.blood_request.status_history.values_list("new_status", flat=True)
        )
        self.assertEqual(
            statuses,
            [RequestStatus.SUBMITTED, RequestStatus.ACKNOWLEDGED, RequestStatus.FULFILLED],
        )


class CancellationTests(RequestTestMixin, TestCase):
    def setUp(self):
        self.blood_request = self.raise_request(
            self.donor, fulfilling_organization=self.bank
        )

    def test_the_requester_can_withdraw(self):
        cancel_request(blood_request=self.blood_request, user=self.donor)
        self.blood_request.refresh_from_db()
        self.assertEqual(self.blood_request.status, RequestStatus.CANCELLED)

    def test_someone_else_cannot_withdraw_it(self):
        with self.assertRaises(PermissionDenied):
            cancel_request(blood_request=self.blood_request, user=self.other_donor)

    def test_the_answering_blood_bank_cannot_withdraw_it(self):
        """They can read it and answer it; withdrawing is the requester's alone."""
        with self.assertRaises(PermissionDenied):
            cancel_request(blood_request=self.blood_request, user=self.bank_staff)

    def test_withdrawing_through_the_view_records_remarks(self):
        self.client.force_login(self.donor)
        self.client.post(
            reverse("requests:cancel", args=[self.blood_request.reference]),
            {"remarks": "Patient transferred."},
        )
        self.blood_request.refresh_from_db()
        self.assertEqual(self.blood_request.status, RequestStatus.CANCELLED)
        self.assertEqual(
            self.blood_request.status_history.last().remarks, "Patient transferred."
        )

    def test_a_get_cannot_cancel(self):
        self.client.force_login(self.donor)
        response = self.client.get(
            reverse("requests:cancel", args=[self.blood_request.reference])
        )
        self.assertEqual(response.status_code, 405)
        self.blood_request.refresh_from_db()
        self.assertEqual(self.blood_request.status, RequestStatus.SUBMITTED)
