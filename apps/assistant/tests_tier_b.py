"""Tier B: the asker's own records.

AD-5 is the whole subject of this file. The assertion that matters most is not
"the record was not in the prompt" but "there was no prompt" - a Tier B question
must not reach a provider at all.
"""

from __future__ import annotations

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.assistant.llm import set_llm_override
from apps.assistant.llm.base import ToolCall
from apps.assistant.llm.fake import FakeLLM
from apps.assistant.services import (
    SIGN_IN_ANSWER,
    TIER_B_EMPTY,
    TIER_B_NOT_FOUND,
    answer_question,
)
from apps.assistant.tools.private import detect_tier_b, my_requests
from apps.catalog.models import BloodComponent, BloodGroup
from apps.core.enums import (
    MembershipStatus,
    OrgType,
    RequestStatus,
    Role,
    VerificationStatus,
)
from apps.organizations.models import Organization, OrganizationMember
from apps.requests.services import change_status, create_request

PASSWORD = "a-str0ng-demo-passphrase"


class TierBTestCase(TestCase):
    MY_WARD = "Ward 7B Oncology Unit"
    THEIR_WARD = "Ward 3A Maternity"

    @classmethod
    def setUpTestData(cls):
        cls.group = BloodGroup.objects.create(code="O-")
        cls.component = BloodComponent.objects.create(name="Packed Red Cells")
        cls.bank = Organization.objects.create(
            name="City Central Blood Bank", org_type=OrgType.BLOOD_BANK,
            city="Hyderabad", verification_status=VerificationStatus.VERIFIED,
        )
        cls.hospital = Organization.objects.create(
            name="St. Anne General Hospital", org_type=OrgType.HOSPITAL,
            city="Hyderabad", verification_status=VerificationStatus.VERIFIED,
        )

        cls.me = cls._user("me@example.com", Role.DONOR)
        cls.them = cls._user("them@example.com", Role.DONOR)
        cls.bank_staff = cls._user("bank@example.com", Role.BLOOD_BANK_STAFF, cls.bank)
        cls.hospital_staff = cls._user(
            "hosp@example.com", Role.HOSPITAL_STAFF, cls.hospital
        )

        cls.mine = create_request(
            requester_user=cls.me, blood_group=cls.group, component=cls.component,
            requested_quantity=3, location=cls.MY_WARD,
            fulfilling_organization=cls.bank, notes="Chemotherapy support.",
        )
        cls.theirs = create_request(
            requester_user=cls.them, blood_group=cls.group, component=cls.component,
            requested_quantity=2, location=cls.THEIR_WARD,
            fulfilling_organization=cls.bank,
        )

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

    def tearDown(self):
        set_llm_override(None)

    def watchful_fake(self):
        """A fake that would record anything sent to it. Nothing should be."""
        fake = FakeLLM(
            tool_call=ToolCall("search_blood_availability", {"blood_group": "O-"}),
            answer="A model wrote this, which should never happen on Tier B.",
        )
        set_llm_override(fake)
        return fake


# --------------------------------------------------------------------------
# Detection, before any provider call
# --------------------------------------------------------------------------


class DetectionTests(TestCase):
    def test_possessive_questions_are_tier_b(self):
        for question in (
            "What is the status of my request?",
            "How are my requests doing?",
            "Has anyone accepted my request yet?",
            "Show me our hospital's requests",
            "Where is my order?",
        ):
            with self.subTest(question=question):
                self.assertIsNotNone(detect_tier_b(question))

    def test_a_reference_makes_a_question_tier_b(self):
        criteria = detect_tier_b("Any news on LL-1A2B3C4D?")
        self.assertEqual(criteria, {"reference": "LL-1A2B3C4D"})

    def test_a_lowercase_reference_is_normalised(self):
        criteria = detect_tier_b("what about ll-1a2b3c4d")
        self.assertEqual(criteria, {"reference": "LL-1A2B3C4D"})

    def test_availability_questions_are_not_tier_b(self):
        for question in (
            "Which blood banks have recorded O- in Hyderabad?",
            "Is there any platelets stock in Pune?",
            "Where are the blood banks in Chennai?",
            "How much O negative is available?",
        ):
            with self.subTest(question=question):
                self.assertIsNone(detect_tier_b(question))

    def test_an_empty_question_is_not_tier_b(self):
        self.assertIsNone(detect_tier_b(""))


# --------------------------------------------------------------------------
# The provider is never contacted
# --------------------------------------------------------------------------


class NoProviderContactTests(TierBTestCase):
    def test_a_tier_b_question_never_reaches_the_provider(self):
        """Not "the record was absent from the prompt" - there was no prompt."""
        fake = self.watchful_fake()
        answer = answer_question("What is the status of my request?", user=self.me)

        self.assertEqual(fake.choose_calls, 0)
        self.assertEqual(fake.phrase_calls, 0)
        self.assertEqual(fake.everything_sent, "")
        self.assertEqual(answer.tier, "B")

    def test_the_question_text_itself_is_not_sent(self):
        """A question can name a ward or a diagnosis. Since classification
        happens locally, even the asker's own wording stays on this machine."""
        fake = self.watchful_fake()
        answer_question(
            f"What is happening with my request for {self.MY_WARD}?", user=self.me
        )
        self.assertNotIn(self.MY_WARD, fake.everything_sent)
        self.assertEqual(fake.choose_calls, 0)

    def test_the_private_record_is_never_sent(self):
        fake = self.watchful_fake()
        answer_question("Status of my requests?", user=self.me)
        self.assertNotIn(self.MY_WARD, fake.everything_sent)
        self.assertNotIn(self.mine.reference, fake.everything_sent)
        self.assertNotIn("Chemotherapy", fake.everything_sent)

    def test_no_model_wording_can_appear_in_a_tier_b_answer(self):
        self.watchful_fake()
        answer = answer_question("Status of my requests?", user=self.me)
        self.assertNotIn("A model wrote this", answer.text)
        self.assertFalse(answer.used_model)

    def test_a_reference_question_does_not_reach_the_provider(self):
        fake = self.watchful_fake()
        answer_question(f"What about {self.mine.reference}?", user=self.me)
        self.assertEqual(fake.choose_calls, 0)
        self.assertEqual(fake.phrase_calls, 0)

    def test_there_is_no_serialised_form_of_a_tier_b_row(self):
        """AD-5 holds partly because no dict/JSON form of a private row exists
        to be handed to a prompt builder by mistake."""
        answer = answer_question("Status of my requests?", user=self.me)
        self.assertEqual(answer.rows, [])
        self.assertTrue(answer.private.requests)
        from apps.requests.models import BloodRequest

        for record in answer.private.requests:
            self.assertIsInstance(record, BloodRequest)


# --------------------------------------------------------------------------
# Scoping: whose records come back
# --------------------------------------------------------------------------


class ScopingTests(TierBTestCase):
    def test_i_see_my_own_request(self):
        answer = answer_question("Status of my requests?", user=self.me)
        references = {r.reference for r in answer.private.requests}
        self.assertIn(self.mine.reference, references)

    def test_i_never_see_another_persons_request(self):
        answer = answer_question("Status of my requests?", user=self.me)
        references = {r.reference for r in answer.private.requests}
        self.assertNotIn(self.theirs.reference, references)

    def test_naming_another_persons_reference_reveals_nothing(self):
        answer = answer_question(f"What about {self.theirs.reference}?", user=self.me)
        self.assertEqual(answer.private.requests, [])
        self.assertEqual(answer.text, TIER_B_NOT_FOUND)
        self.assertNotIn(self.THEIR_WARD, answer.text)

    def test_an_unknown_reference_reads_identically_to_a_foreign_one(self):
        """Distinguishing the two would confirm which references exist."""
        foreign = answer_question(f"What about {self.theirs.reference}?", user=self.me)
        unknown = answer_question("What about LL-00000000?", user=self.me)
        self.assertEqual(foreign.text, unknown.text)

    def test_an_anonymous_asker_is_asked_to_sign_in_and_shown_nothing(self):
        from django.contrib.auth.models import AnonymousUser

        fake = self.watchful_fake()
        answer = answer_question("Status of my requests?", user=AnonymousUser())
        self.assertEqual(answer.text, SIGN_IN_ANSWER)
        self.assertIsNone(answer.private)
        self.assertEqual(fake.choose_calls, 0)

    def test_no_user_at_all_is_treated_as_anonymous(self):
        answer = answer_question("Status of my requests?")
        self.assertEqual(answer.text, SIGN_IN_ANSWER)

    def test_a_user_with_no_requests_is_told_so(self):
        nobody = self._user("nobody@example.com", Role.DONOR)
        answer = answer_question("Status of my requests?", user=nobody)
        self.assertEqual(answer.text, TIER_B_EMPTY)

    def test_blood_bank_staff_see_requests_routed_to_them(self):
        answer = answer_question("What are my requests?", user=self.bank_staff)
        references = {r.reference for r in answer.private.requests}
        self.assertIn(self.mine.reference, references)
        self.assertIn(self.theirs.reference, references)

    def test_hospital_staff_do_not_see_unrelated_requests(self):
        answer = answer_question("What are my requests?", user=self.hospital_staff)
        self.assertEqual(answer.private.requests, [])

    def test_scoping_reuses_the_request_selector_rather_than_reimplementing_it(self):
        from apps.requests.selectors import requests_visible_to

        direct = set(requests_visible_to(self.me).values_list("reference", flat=True))
        via_tier_b = {r.reference for r in my_requests(self.me).requests}
        self.assertEqual(direct, via_tier_b)


# --------------------------------------------------------------------------
# What the page shows
# --------------------------------------------------------------------------


class TierBPageTests(TierBTestCase):
    def ask(self, question="What is the status of my requests?"):
        return self.client.post(reverse("assistant:ask"), {"question": question})

    def test_my_request_is_rendered_with_its_status(self):
        self.watchful_fake()
        self.client.force_login(self.me)
        response = self.ask()
        self.assertContains(response, self.mine.reference)
        self.assertContains(response, "Submitted")

    def test_the_page_states_that_no_model_was_involved(self):
        self.watchful_fake()
        self.client.force_login(self.me)
        response = self.ask()
        self.assertContains(response, "no language model was involved")

    def test_another_persons_ward_never_renders(self):
        self.watchful_fake()
        self.client.force_login(self.me)
        response = self.ask()
        self.assertNotContains(response, self.THEIR_WARD)
        self.assertNotContains(response, self.theirs.reference)

    def test_an_anonymous_visitor_is_prompted_to_sign_in(self):
        self.watchful_fake()
        response = self.ask()
        self.assertContains(response, "Sign in and ask again")
        self.assertNotContains(response, self.mine.reference)

    def test_a_status_is_not_rendered_as_an_allocation(self):
        """AD-11 holds on this surface too."""
        self.watchful_fake()
        self.client.force_login(self.me)
        response = self.ask()
        self.assertContains(response, "not an allocation")

    def test_an_acknowledged_request_still_refuses_to_claim_units_are_held(self):
        change_status(
            blood_request=self.mine,
            new_status=RequestStatus.ACKNOWLEDGED,
            user=self.bank_staff,
            remarks="Looking into it.",
        )
        self.watchful_fake()
        self.client.force_login(self.me)
        response = self.ask()
        self.assertContains(response, "Acknowledged")
        self.assertContains(response, "no units are being held")

    def test_tier_a_still_works_for_a_signed_in_user(self):
        """Signing in must not turn every question into a private one."""
        fake = self.watchful_fake()
        self.client.force_login(self.me)
        self.client.post(
            reverse("assistant:ask"),
            {"question": "Which blood banks have recorded O- in Hyderabad?"},
        )
        self.assertEqual(fake.choose_calls, 1)
