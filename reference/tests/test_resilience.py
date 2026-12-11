"""Provider outage behaviour (ADR-06, ADR-07): degraded answers, no handoff flood, bounded requests, circuit breaker."""
import httpx
import openai

from agent import resilience
from agent.guards import canned
from tests.fakes import AgentTestCase


def provider_error(text):
    raise openai.APIConnectionError(request=httpx.Request("POST", "http://provider.invalid"))


def invalid_reply(text):
    raise ValueError("not a RouteDecision")


class DegradedModeTest(AgentTestCase):
    def setUp(self):
        super().setUp()
        self.model.route_fn = provider_error

    def test_a_clear_knowledge_base_match_is_answered_without_any_model_call_or_handoff(self):
        state = self.run_query("What are your branch hours?")
        self.assertEqual(state["decision"], "degraded")
        self.assertIn("142 branches", state["response"])
        self.assertIn(canned("degraded_intro"), state["response"])
        self.assertIsNone(state.get("handoff"))
        self.assertEqual(self.model.answered, [])

    def test_without_a_match_the_customer_gets_the_fixed_try_again_reply_and_no_handoff(self):
        state = self.run_query("What's the weather in Chicago today?")
        self.assertEqual(state["response"], canned("unavailable"))
        self.assertIsNone(state.get("handoff"))

    def test_the_reply_language_follows_the_message(self):
        self.assertEqual(self.run_query("¿Cuál es el clima hoy en Madrid?")["response"], canned("unavailable", "es"))

    def test_a_customer_who_reports_fraud_or_asks_for_a_person_still_reaches_a_human(self):
        for text in ("Someone used my card without my permission.", "I need to talk to a manager."):
            self.assertEqual(self.run_query(text)["handoff"]["reason"], "SYSTEM_FAILURE", text)

    def test_automatic_handoffs_are_capped_per_minute(self):
        resilience.HANDOFFS_PER_MINUTE = 1
        self.addCleanup(setattr, resilience, "HANDOFFS_PER_MINUTE", 20)
        first = self.run_query("I want to talk to a person.", thread_id="a")
        second = self.run_query("I want to talk to a person.", thread_id="b")
        self.assertIsNotNone(first.get("handoff"))
        self.assertIsNone(second.get("handoff"))
        self.assertEqual(second["response"], canned("unavailable"))


class RequestBudgetAndBreakerTest(AgentTestCase):
    def test_a_provider_error_is_not_retried_by_the_router_but_an_invalid_reply_is(self):
        self.model.route_fn = provider_error
        self.run_query("What are your branch hours?")
        self.assertEqual(len(self.model.routed), 1)  # the client already retried transient errors
        self.model.routed.clear()
        self.model.route_fn = invalid_reply
        self.run_query("What are your branch hours?")
        self.assertEqual(len(self.model.routed), 2)

    def test_the_breaker_opens_after_repeated_provider_failures_and_recovers(self):
        self.model.route_fn = provider_error
        for _ in range(resilience.FAILURES_TO_OPEN):
            self.run_query("What are your branch hours?")
        calls = len(self.model.routed)
        self.assertFalse(resilience.provider_available())
        state = self.run_query("What are your branch hours?")
        self.assertEqual(len(self.model.routed), calls, "an open breaker must not call the provider")
        self.assertEqual(state["decision"], "degraded")
        resilience._open_until = 0.0  # the open window has passed: one probe is allowed
        self.run_query("What are your branch hours?")
        self.assertEqual(len(self.model.routed), calls + 1)
        self.assertFalse(resilience.provider_available(), "one failure after the window reopens the breaker")

    def test_a_success_resets_the_failure_count(self):
        self.model.route_fn = provider_error
        for _ in range(resilience.FAILURES_TO_OPEN - 1):
            self.run_query("What are your branch hours?")
        resilience.record_success()
        self.run_query("What are your branch hours?")
        self.assertTrue(resilience.provider_available())
