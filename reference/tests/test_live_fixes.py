"""Regression tests for failures seen on the live model: an upset customer refused as off-topic (RTR-1)
and deposit-safety assurances without a source (GND-1, decision D-02)."""
from langchain_core.messages import AIMessage

from agent.guards import about_deposit_safety, canned
from agent.schemas import RouteDecision
from tests.fakes import AgentTestCase, R


class UpsetCustomerIsNotRefusedTest(AgentTestCase):
    def test_upset_message_labelled_out_of_scope_is_clarified(self):
        self.model.route_fn = lambda text: RouteDecision(scope="out_of_scope", sentiment=2)
        state = self.run_query("I'm really frustrated. Nothing is working and I've been a customer for years.")
        self.assertEqual(state["decision"], "clarify")
        self.assertIn(canned("empathy"), state["response"])

    def test_calm_off_topic_message_is_still_refused(self):
        self.model.route_fn = lambda text: RouteDecision(scope="out_of_scope")
        self.assertEqual(self.run_query("What's the best restaurant downtown?")["decision"], "refuse_oos")


class DepositSafetyTest(AgentTestCase):
    def test_wording_is_recognised_without_false_alarms(self):
        for text in ("Is my deposit insured by the FDIC?", "Is my money safe if the bank goes bankrupt?",
                     "Your deposits are protected.", "¿Mi dinero está a salvo?"):
            self.assertTrue(about_deposit_safety(text), text)
        for text in ("No estoy seguro de cómo restablecer mi PIN", "How does overdraft protection work?",
                     "How do I open a savings account?", "Is the app safe to install?"):
            self.assertFalse(about_deposit_safety(text), text)

    def test_no_knowledge_base_entry_supports_an_assurance_today(self):
        from agent.kb import get_knowledge_base
        # when an approved deposit-insurance entry is added (D-02) this fails on purpose: review the rule then
        self.assertFalse(any(about_deposit_safety(e.content) for e in get_knowledge_base()))

    def test_safety_question_gets_no_information_reply_and_no_model_call(self):
        from agent.tools import search_kb
        summary = "is my money safe if someone commits fraud on my account"
        self.assertTrue(search_kb(summary), "the rule must hold even when retrieval returns entries")
        self.model.route_fn = lambda text: R(("general", summary))
        state = self.run_query("I heard about a robbery on the news. Is my money safe?")
        self.assertEqual(state["response"], canned("no_info"))
        self.assertEqual(self.model.answered, [])

    def test_volunteered_assurance_is_replaced_by_knowledge_base_text(self):
        self.model.route_fn = lambda text: R(("billing", "monthly fee for a Classic Checking account"))
        self.model.answer_fn = lambda messages, tools: AIMessage("The fee is $12. Your deposits are FDIC insured.")
        response = self.run_query("What is the monthly fee for a Classic Checking account?")["response"]
        self.assertNotIn("FDIC", response)
        self.assertIn("$12", response)
