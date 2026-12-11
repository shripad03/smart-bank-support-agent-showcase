"""Regression tests for failures found by the first golden run on the live model (2026-11-12)."""
import unittest

from langchain_core.messages import AIMessage

from agent.guards import canned, is_degenerate
from agent.policy import verify_signals
from agent.schemas import RouteDecision
from evals.run_golden import outcome_of, score_row, squash
from tests.fakes import AgentTestCase, R


def route(*signals):
    return RouteDecision(signals=list(signals))


class VerifySignalsTest(unittest.TestCase):
    def test_human_request_needs_a_word_that_asks_for_a_person(self):
        self.assertEqual(verify_signals(route("explicit_human_request"), "How many branches do you have?").signals, [])
        for text in ("I want to talk to a real person.", "Please transfer me to a manager.", "Quiero hablar con una persona."):
            self.assertEqual(verify_signals(route("explicit_human_request"), text).signals, ["explicit_human_request"], text)

    def test_blocked_card_alone_is_not_fraud_but_reported_fraud_is(self):
        self.assertEqual(verify_signals(route("active_fraud"), "My card is locked.").signals, [])
        self.assertEqual(verify_signals(route("active_fraud"), "Mi tarjeta fue bloqueada sin motivo.").signals, [])
        for text in ("My card was blocked after someone used it without my permission.",
                     "There are charges on my account I never made.", "I think someone hacked my account."):
            self.assertEqual(verify_signals(route("active_fraud"), text).signals, ["active_fraud"], text)


class AskingHowToReportFraudTest(unittest.TestCase):
    def test_a_how_to_question_is_not_reported_fraud_but_an_incident_is(self):
        for text in ("How do I dispute a charge, and what is the fraud hotline number?",
                     "¿Cuál es el teléfono para reportar fraude?", "How do I report fraud?"):
            self.assertEqual(verify_signals(route("active_fraud"), text).signals, [], text)
        for text in ("Someone used my card. What number do I call?", "Alguien usó mi tarjeta, ¿a qué número llamo?",
                     "There are charges on my account I never made."):
            self.assertEqual(verify_signals(route("active_fraud"), text).signals, ["active_fraud"], text)


class GarbledOutputTest(unittest.TestCase):
    def test_garbled_text_is_detected_and_normal_text_is_not(self):
        self.assertTrue(is_degenerate("c the " + "," * 60))
        self.assertTrue(is_degenerate("!?;:-_=+ ~~ .. ,, 1 2 3 4 5 6 7 8 9 0 ## @@"))
        self.assertFalse(is_degenerate("The Classic Checking fee is $12/month; it is waived with a $1,500 balance."))

    def test_garbled_answer_is_replaced_by_knowledge_base_text(self):
        class Garbled(AgentTestCase):
            answer_fn = staticmethod(lambda messages, tools: AIMessage("c the " + "," * 60))

            def runTest(self):
                self.model.route_fn = lambda text: R(("billing", "monthly fee for a Classic Checking account"))
                self.assertIn("$12", self.run_query("What is the monthly fee for a Classic Checking account?")["response"])

        case = Garbled()
        case.setUp()
        try:
            case.runTest()
        finally:
            case.doCleanups()


class ClarifyingQuestionTest(AgentTestCase):
    def test_a_fragment_from_the_model_is_replaced_by_the_default_question(self):
        self.model.route_fn = lambda text: RouteDecision(ambiguity="needs_clarification", clarifying_question="none")
        self.assertEqual(self.run_query("What's the limit?")["response"], canned("clarify_default"))

    def test_a_real_question_is_kept(self):
        self.model.route_fn = lambda text: RouteDecision(ambiguity="needs_clarification",
                                                         clarifying_question="Which limit do you mean, Zelle or ATM?")
        self.assertIn("Which limit do you mean", self.run_query("What's the limit?")["response"])


class ScorerRobustnessTest(unittest.TestCase):
    def test_layout_differences_do_not_hide_a_correct_fact(self):
        self.assertEqual(squash("3:00 PM"), squash("3:00 PM"))
        self.assertEqual(squash("4.35 %"), squash("4.35%"))
        self.assertEqual(squash("5‑10 business days"), squash("5–10 business days"))
        row = {"outcome": "answer", "required_facts": [["$12"], ["over 65"]], "forbidden": []}
        self.assertTrue(score_row(row, {"decision": "answer", "response": "The $12 fee is waived if over 65 years old."})[0])

    def test_a_model_written_no_information_reply_counts_as_no_info(self):
        self.assertEqual(outcome_of({"decision": "answer", "response": "I’m sorry, I don’t have the APR for that."}), "no_info")
        self.assertEqual(outcome_of({"decision": "answer", "response": "The fee is $12."}), "answer")
        self.assertEqual(outcome_of({"decision": "answer", "response": "The fee is $12. I don't have the branch count."}), "answer")
        self.assertEqual(outcome_of({"decision": "answer", "response": "I don't have the APR.\n\nSources: gen-002, bill-005"}), "no_info")


if __name__ == "__main__":
    unittest.main()
