"""Open-case honesty (AC-22, REL-2) and the escalation score boundaries (AC-20)."""
import unittest

from agent.policy import ESCALATE_AT, HIGH_AT, Escalation, score_escalation
from agent.schemas import RouteDecision
from tests.fakes import AgentTestCase, R


class OpenHandoffAddendumTest(AgentTestCase):
    VAGUE = "I'm really frustrated. Nothing is working and I've been a customer for years."

    def test_a_follow_up_on_an_open_handoff_is_really_recorded(self):
        self.model.route_fn = lambda text: RouteDecision(sentiment=2, signals=["explicit_human_request"])
        first = self.run_query("I want to talk to a manager.", thread_id="t1")
        self.assertIsNotNone(first["handoff"])
        self.model.route_fn = lambda text: RouteDecision(ambiguity="needs_clarification", sentiment=1)
        second = self.run_query("Hello? Is anyone there? It is about my card ending 4242 4242 4242 4242.", thread_id="t1")
        self.assertIn("added your latest message", second["response"])
        self.assertEqual(len(second["handoff"]["addenda"]), 1)
        self.assertIn("[number]", second["handoff"]["addenda"][0])  # the card number is redacted before it is stored
        lines = [e for e in self.log_events("handoffs.jsonl") if e.get("event") == "handoff_addendum"]
        self.assertEqual([e["handoff_id"] for e in lines], [first["handoff"]["handoff_id"]])
        self.assertEqual(lines[0]["thread_id"], "t1")


class ScoreBoundaryTest(unittest.TestCase):
    def esc(self, **route):
        return score_escalation(RouteDecision(**route))

    def test_thresholds_are_30_and_60(self):
        self.assertEqual((ESCALATE_AT, HIGH_AT), (30, 60))

    def test_the_29_to_30_and_59_to_60_boundaries(self):
        self.assertFalse(Escalation(score=29).escalate)
        self.assertTrue(Escalation(score=30).escalate)
        self.assertEqual((Escalation(score=59).priority, Escalation(score=60).priority), ("MEDIUM", "HIGH"))

    def test_amount_modifiers_apply_at_250_and_1000_but_never_alone(self):
        for amount, expected in ((249, 0), (250, 10), (999, 10), (1000, 20)):
            esc = score_escalation(RouteDecision(signals=["explicit_human_request"], amount_usd=amount))
            self.assertEqual(esc.score, 40 + expected, amount)
        alone = score_escalation(RouteDecision(amount_usd=5000, sentiment=2))
        self.assertEqual(alone.score, 25)  # emotion and an amount alone stay below the threshold

    def test_a_non_emotion_reason_plus_modifiers_can_reach_the_boundaries(self):
        customer = {"open_tickets": [{"status": "Open"}], "tier": "Premier", "tenure_years": 6}
        esc = score_escalation(RouteDecision(signals=["explicit_human_request"], amount_usd=300), customer=customer)
        self.assertEqual(esc.score, 40 + 10 + 10 + 5 + 5)
        self.assertEqual(esc.priority, "HIGH")


if __name__ == "__main__":
    unittest.main()
