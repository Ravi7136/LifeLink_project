"""The assistant.

AD-21: every test here uses a fake provider. No test reaches a network - that
would be slow, flaky, cost money, and it could not reproduce the failures that
actually matter: a hallucinated quantity, an invented blood group, a dead
provider, a private record leaking into a prompt.
"""

from __future__ import annotations

import pathlib

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.assistant import ratelimit
from apps.assistant.grounding import answer_is_grounded, rows_match_criteria
from apps.assistant.llm import set_llm_override
from apps.assistant.llm.base import ToolCall
from apps.assistant.llm.fake import DeadLLM, FakeLLM
from apps.assistant.services import OFF_TOPIC_ANSWER, answer_question
from apps.assistant.tools.fallback import intent_from_text
from apps.assistant.tools.registry import (
    InvalidToolArguments,
    ToolResult,
    run_tool,
    validate_arguments,
)
from apps.catalog.models import BloodComponent, BloodGroup
from apps.core.enums import OrgType, Role, VerificationStatus
from apps.inventory.models import InventoryRecord
from apps.organizations.models import Organization
from apps.requests.services import create_request


class AssistantTestCase(TestCase):
    """Shared public data, plus one private request to prove it never leaks."""

    PRIVATE_LOCATION = "Ward 7B Oncology Unit"

    @classmethod
    def setUpTestData(cls):
        cls.o_neg = BloodGroup.objects.create(code="O-")
        cls.a_pos = BloodGroup.objects.create(code="A+")
        cls.packed = BloodComponent.objects.create(name="Packed Red Cells")
        cls.platelets = BloodComponent.objects.create(name="Platelets")

        cls.bank = Organization.objects.create(
            name="City Central Blood Bank", org_type=OrgType.BLOOD_BANK,
            city="Hyderabad", contact_number="+91 40 1234 5678",
            verification_status=VerificationStatus.VERIFIED,
        )
        cls.pune_bank = Organization.objects.create(
            name="Pune Lifeline Blood Centre", org_type=OrgType.BLOOD_BANK,
            city="Pune", verification_status=VerificationStatus.VERIFIED,
        )
        cls.hidden_bank = Organization.objects.create(
            name="Unverified Pilot Bank", org_type=OrgType.BLOOD_BANK,
            city="Hyderabad", verification_status=VerificationStatus.PENDING,
        )

        InventoryRecord.objects.create(
            organization=cls.bank, blood_group=cls.o_neg,
            component=cls.packed, recorded_quantity=12,
        )
        InventoryRecord.objects.create(
            organization=cls.pune_bank, blood_group=cls.a_pos,
            component=cls.platelets, recorded_quantity=4,
        )
        InventoryRecord.objects.create(
            organization=cls.hidden_bank, blood_group=cls.o_neg,
            component=cls.packed, recorded_quantity=99,
        )

        # A private record. Nothing in Tier A may ever carry this string.
        cls.patient = User.objects.create_user(
            email="patient@example.com", password="a-str0ng-demo-passphrase",
            full_name="Private Patient", role=Role.DONOR,
        )
        create_request(
            requester_user=cls.patient, blood_group=cls.o_neg,
            component=cls.packed, requested_quantity=3,
            location=cls.PRIVATE_LOCATION,
            fulfilling_organization=cls.bank,
        )

    def tearDown(self):
        set_llm_override(None)
        cache.clear()

    def use(self, llm):
        set_llm_override(llm)
        return llm


# --------------------------------------------------------------------------
# AD-7: every model-supplied parameter is validated before execution
# --------------------------------------------------------------------------


class ArgumentValidationTests(AssistantTestCase):
    def test_a_real_blood_group_passes(self):
        cleaned = validate_arguments(
            "search_blood_availability", {"blood_group": "O-"}
        )
        self.assertEqual(cleaned, {"blood_group": "O-"})

    def test_an_invented_blood_group_is_refused(self):
        with self.assertRaises(InvalidToolArguments):
            validate_arguments(
                "search_blood_availability", {"blood_group": "Z+"}
            )

    def test_the_typographic_minus_is_normalised(self):
        """AD-19. Models readily emit U+2212 for a negative group, which would
        match nothing at all in the database."""
        cleaned = validate_arguments(
            "search_blood_availability", {"blood_group": "O−"}
        )
        self.assertEqual(cleaned, {"blood_group": "O-"})

    def test_lowercase_and_spacing_are_tolerated(self):
        cleaned = validate_arguments(
            "search_blood_availability", {"blood_group": " o- "}
        )
        self.assertEqual(cleaned, {"blood_group": "O-"})

    def test_a_shortened_component_name_resolves(self):
        cleaned = validate_arguments(
            "search_blood_availability", {"component": "platelet"}
        )
        self.assertEqual(cleaned, {"component": "Platelets"})

    def test_an_invented_component_is_refused(self):
        with self.assertRaises(InvalidToolArguments):
            validate_arguments(
                "search_blood_availability", {"component": "Unicorn Serum"}
            )

    def test_a_nonsense_city_is_refused(self):
        with self.assertRaises(InvalidToolArguments):
            validate_arguments(
                "search_blood_availability", {"city": "'; DROP TABLE users; --"}
            )

    def test_a_non_string_argument_is_refused(self):
        with self.assertRaises(InvalidToolArguments):
            validate_arguments(
                "search_blood_availability", {"blood_group": {"nested": 1}}
            )

    def test_an_unknown_tool_name_is_refused(self):
        """AD-6: the model picks from a fixed registry. It cannot name its own."""
        with self.assertRaises(InvalidToolArguments):
            validate_arguments("run_raw_sql", {"query": "select 1"})

    def test_invented_parameters_are_dropped_not_passed_on(self):
        """A model that invents `limit` or `organization_id` must not have it
        reach a queryset, where it could widen what the tool may return."""
        cleaned = validate_arguments(
            "search_blood_availability",
            {"blood_group": "O-", "limit": 10000, "organization_id": 3},
        )
        self.assertEqual(cleaned, {"blood_group": "O-"})

    def test_there_is_no_path_to_a_query_that_skips_validation(self):
        with self.assertRaises(InvalidToolArguments):
            run_tool("search_blood_availability", {"blood_group": "NOPE"})


# --------------------------------------------------------------------------
# AD-5: the two-tier data rule
# --------------------------------------------------------------------------


class TierADataRuleTests(AssistantTestCase):
    def ask(self, question="Any O- in Hyderabad?", **kwargs):
        llm = self.use(
            FakeLLM(
                tool_call=ToolCall(
                    "search_blood_availability",
                    {"blood_group": "O-", "city": "Hyderabad"},
                ),
                **kwargs,
            )
        )
        return llm, answer_question(question)

    def test_a_private_request_location_is_never_sent_to_the_provider(self):
        """The whole two-tier rule in one assertion: a Tier A question must not
        put a patient's ward into a prompt."""
        llm, _ = self.ask()
        self.assertNotIn(self.PRIVATE_LOCATION, llm.everything_sent)

    def test_no_user_email_is_ever_sent_to_the_provider(self):
        llm, _ = self.ask()
        self.assertNotIn("patient@example.com", llm.everything_sent)
        self.assertNotIn("Private Patient", llm.everything_sent)

    def test_the_grounding_payload_carries_only_public_fields(self):
        llm, _ = self.ask()
        grounding = llm.seen_grounding[0]
        for public in ("City Central Blood Bank", "Hyderabad", "O-", "12"):
            self.assertIn(public, grounding)
        for private in ("requester", "patient", "reference", "LL-"):
            self.assertNotIn(private, grounding)

    def test_unverified_blood_banks_do_not_reach_the_provider(self):
        """The assistant runs the same selectors the public page runs, so what
        is hidden on the website is hidden from the model too."""
        llm, answer = self.ask()
        self.assertNotIn("Unverified Pilot Bank", llm.everything_sent)
        self.assertNotIn("99", llm.everything_sent)
        self.assertNotIn("Unverified Pilot Bank", answer.text)

    def test_every_row_sent_carries_its_timestamp(self):
        """AD-11: the model cannot report a quantity without an age, because it
        is never given one without an age."""
        llm, answer = self.ask()
        self.assertTrue(answer.rows)
        for row in answer.rows:
            self.assertIn("last_updated_at", row)
            self.assertIn("recorded_units", row)
        self.assertIn("last_updated_at", llm.seen_grounding[0])


# --------------------------------------------------------------------------
# AD-8: empty results never reach the model
# --------------------------------------------------------------------------


class EmptyResultTests(AssistantTestCase):
    def test_the_model_is_not_consulted_when_there_are_no_rows(self):
        llm = self.use(
            FakeLLM(
                tool_call=ToolCall(
                    "search_blood_availability",
                    {"blood_group": "A+", "city": "Hyderabad"},
                )
            )
        )
        answer = answer_question("Any A+ in Hyderabad?")
        self.assertEqual(answer.rows, [])
        self.assertEqual(llm.phrase_calls, 0)
        self.assertIn("nothing was recorded", answer.text)

    def test_an_empty_answer_does_not_claim_unavailability(self):
        """"Nothing recorded" is not "none available" - the distinction this
        whole project is built on."""
        self.use(
            FakeLLM(
                tool_call=ToolCall(
                    "search_blood_availability", {"blood_group": "A+", "city": "Hyderabad"}
                )
            )
        )
        answer = answer_question("Any A+ in Hyderabad?")
        self.assertIn("not that nothing is available", answer.text)


# --------------------------------------------------------------------------
# AD-10: never trust what came back, or what the model says about it
# --------------------------------------------------------------------------


class GroundingTests(AssistantTestCase):
    def result(self):
        return run_tool("search_blood_availability", {"blood_group": "O-"})

    def test_a_quantity_the_model_was_given_is_grounded(self):
        result = self.result()
        self.assertTrue(
            answer_is_grounded(
                "City Central Blood Bank recorded 12 units of O-.", result
            )
        )

    def test_a_quantity_the_model_invented_is_not_grounded(self):
        result = self.result()
        self.assertFalse(
            answer_is_grounded(
                "City Central Blood Bank recorded 47 units of O-.", result
            )
        )

    def test_a_hallucinated_number_is_replaced_by_the_database_answer(self):
        self.use(
            FakeLLM(
                tool_call=ToolCall("search_blood_availability", {"blood_group": "O-"}),
                answer="There are 500 units of O- waiting reserved for you.",
            )
        )
        answer = answer_question("Any O-?")
        self.assertNotIn("500", answer.text)
        self.assertFalse(answer.used_model)
        self.assertIn("12", answer.text)
        self.assertTrue(any("did not match" in note for note in answer.notes))

    def test_a_grounded_answer_is_passed_through(self):
        self.use(
            FakeLLM(
                tool_call=ToolCall("search_blood_availability", {"blood_group": "O-"}),
                answer="City Central Blood Bank recorded 12 units of O- as shown.",
            )
        )
        answer = answer_question("Any O-?")
        self.assertIn("12 units", answer.text)
        self.assertTrue(answer.used_model)

    def test_rows_are_checked_against_the_criteria_they_were_fetched_with(self):
        honest = self.result()
        self.assertTrue(rows_match_criteria(honest))

        lying = ToolResult(
            tool="search_blood_availability",
            criteria={"blood_group": "O-"},
            rows=[{"blood_group": "A+", "city": "Hyderabad"}],
        )
        self.assertFalse(rows_match_criteria(lying))

    def test_an_empty_model_response_falls_back_to_the_database(self):
        self.use(
            FakeLLM(
                tool_call=ToolCall("search_blood_availability", {"blood_group": "O-"}),
                answer="",
            )
        )
        answer = answer_question("Any O-?")
        self.assertIn("12", answer.text)
        self.assertFalse(answer.used_model)


# --------------------------------------------------------------------------
# Requirements 15.10: graceful degradation
# --------------------------------------------------------------------------


class GracefulDegradationTests(AssistantTestCase):
    def test_a_dead_provider_still_produces_a_database_answer(self):
        self.use(DeadLLM())
        answer = answer_question("Which blood banks have O- in Hyderabad?")
        self.assertIn("City Central Blood Bank", answer.text)
        self.assertIn("12", answer.text)
        self.assertFalse(answer.used_model)
        self.assertTrue(any("unavailable" in note for note in answer.notes))

    def test_a_provider_that_dies_midway_still_answers(self):
        """Classification succeeded, phrasing failed. The rows are already in
        hand, so there is no reason to apologise."""
        self.use(
            FakeLLM(
                tool_call=ToolCall("search_blood_availability", {"blood_group": "O-"}),
                fail_on_phrase=True,
            )
        )
        answer = answer_question("Any O-?")
        self.assertIn("12", answer.text)
        self.assertFalse(answer.used_model)

    def test_core_search_is_unaffected_by_a_dead_provider(self):
        self.use(DeadLLM())
        response = self.client.get(reverse("core:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "City Central Blood Bank")

    def test_the_offline_fallback_never_claims_a_reservation(self):
        self.use(DeadLLM())
        answer = answer_question("Any O- in Hyderabad?")
        self.assertIn("not confirmed availability", answer.text)
        for forbidden in ("reserved", "guaranteed", "held for you"):
            self.assertNotIn(forbidden, answer.text.lower())


class OfflineIntentTests(AssistantTestCase):
    def test_a_blood_group_is_extracted_without_a_model(self):
        tool, arguments = intent_from_text("Do you have any O- in Hyderabad?")
        self.assertEqual(tool, "search_blood_availability")
        self.assertEqual(arguments["blood_group"], "O-")
        self.assertEqual(arguments["city"], "Hyderabad")

    def test_ab_negative_is_not_mistaken_for_b_negative(self):
        _, arguments = intent_from_text("Any AB- available?")
        self.assertEqual(arguments["blood_group"], "AB-")

    def test_a_location_question_routes_to_the_blood_bank_list(self):
        tool, arguments = intent_from_text("Where are the blood banks in Chennai?")
        self.assertEqual(tool, "list_blood_banks")
        self.assertEqual(arguments, {"city": "Chennai"})

    def test_a_component_is_extracted(self):
        _, arguments = intent_from_text("Any Platelets stock?")
        self.assertEqual(arguments["component"], "Platelets")

    def test_the_fallback_arguments_still_go_through_validation(self):
        """The offline path is not a side door into the query layer."""
        self.use(DeadLLM())
        answer = answer_question("Do you have any Z+ blood?")
        self.assertNotIn("Z+", answer.text)


# --------------------------------------------------------------------------
# Off-topic, rate limiting and the page itself
# --------------------------------------------------------------------------


class OffTopicTests(AssistantTestCase):
    def test_no_tool_chosen_means_a_polite_redirection(self):
        self.use(FakeLLM(tool_call=None))
        answer = answer_question("What is the capital of France?")
        self.assertEqual(answer.text, OFF_TOPIC_ANSWER)

    def test_an_empty_question_consults_nothing(self):
        llm = self.use(FakeLLM())
        answer = answer_question("   ")
        self.assertEqual(llm.choose_calls, 0)
        self.assertEqual(answer.text, OFF_TOPIC_ANSWER)


class RateLimitTests(AssistantTestCase):
    def setUp(self):
        cache.clear()
        self.use(
            FakeLLM(
                tool_call=ToolCall("search_blood_availability", {"blood_group": "O-"}),
                answer="City Central Blood Bank recorded 12 units.",
            )
        )

    def post(self):
        return self.client.post(reverse("assistant:ask"), {"question": "Any O-?"})

    def test_questions_are_allowed_up_to_the_limit(self):
        for i in range(ratelimit.MAX_QUESTIONS_PER_WINDOW):
            with self.subTest(question=i):
                response = self.post()
                self.assertIsNotNone(response.context["answer"])

    def test_the_next_question_is_refused(self):
        for _ in range(ratelimit.MAX_QUESTIONS_PER_WINDOW):
            self.post()
        response = self.post()
        self.assertIsNone(response.context["answer"])
        self.assertFalse(response.context["limit"].allowed)
        self.assertContains(response, "Too many questions")

    def test_a_refused_question_points_at_the_unlimited_search(self):
        for _ in range(ratelimit.MAX_QUESTIONS_PER_WINDOW + 1):
            response = self.post()
        self.assertContains(response, reverse("core:home"))

    def test_signed_in_users_are_limited_separately_from_each_other(self):
        other = User.objects.create_user(
            email="other@example.com", password="a-str0ng-demo-passphrase",
            full_name="Other", role=Role.DONOR,
        )
        self.client.force_login(self.patient)
        for _ in range(ratelimit.MAX_QUESTIONS_PER_WINDOW):
            self.post()
        self.assertFalse(self.post().context["limit"].allowed)

        self.client.force_login(other)
        self.assertTrue(self.post().context["limit"].allowed)


class AssistantPageTests(AssistantTestCase):
    def test_the_page_renders_for_anyone(self):
        response = self.client.get(reverse("assistant:ask"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ask the assistant")

    def test_the_page_states_the_two_tier_promise(self):
        response = self.client.get(reverse("assistant:ask"))
        self.assertContains(response, "the model never sees them")

    def test_an_answer_says_whether_a_model_was_involved(self):
        self.use(
            FakeLLM(
                tool_call=ToolCall("search_blood_availability", {"blood_group": "O-"}),
                answer="City Central Blood Bank recorded 12 units as of then.",
            )
        )
        response = self.client.post(reverse("assistant:ask"), {"question": "Any O-?"})
        self.assertContains(response, "Phrased by a language model")

    def test_a_database_answer_says_no_model_was_involved(self):
        self.use(DeadLLM())
        response = self.client.post(reverse("assistant:ask"), {"question": "Any O-?"})
        self.assertContains(response, "no language model was involved")

    def test_the_htmx_fragment_is_not_a_full_page(self):
        self.use(
            FakeLLM(
                tool_call=ToolCall("search_blood_availability", {"blood_group": "O-"}),
                answer="City Central Blood Bank recorded 12 units as of then.",
            )
        )
        response = self.client.post(
            reverse("assistant:ask"),
            {"question": "Any O-?"},
            headers={"hx-request": "true"},
        )
        body = response.content.decode()
        self.assertNotIn("<html", body)
        self.assertIn("City Central Blood Bank", body)


# --------------------------------------------------------------------------
# AD-9: one LLM port, enforced structurally
# --------------------------------------------------------------------------


class ProviderIsolationTests(TestCase):
    def test_no_provider_sdk_is_imported_outside_the_llm_package(self):
        """AD-9 is only true while this passes. If a view imports `openai`
        directly, swapping provider stops being a configuration change."""
        apps_root = pathlib.Path(__file__).resolve().parent.parent
        port_package = apps_root / "assistant" / "llm"
        offenders = []

        for path in apps_root.rglob("*.py"):
            if port_package in path.parents or path.name == "tests.py":
                continue
            source = path.read_text(encoding="utf-8")
            for line in source.splitlines():
                stripped = line.strip()
                if stripped.startswith(("import openai", "from openai")):
                    offenders.append(f"{path.relative_to(apps_root)}: {stripped}")

        self.assertEqual(offenders, [], f"Provider SDK imported outside the port: {offenders}")

    def test_the_port_has_exactly_the_two_methods_the_app_needs(self):
        from apps.assistant.llm.base import LLMPort

        self.assertEqual(
            sorted(LLMPort.__abstractmethods__), ["choose_tool", "phrase_answer"]
        )
