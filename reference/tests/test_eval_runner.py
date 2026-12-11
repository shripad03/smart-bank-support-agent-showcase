"""Offline check of the evaluation runner: every scenario produces a row, and a router outage is visible in its row."""
import unittest

from tests.fakes import AgentTestCase, load_queries, router_for_scenarios
from evals.run_eval import run


class EvalRunnerTest(AgentTestCase):
    def test_offline_run_returns_one_row_per_scenario_without_errors(self):
        rows = run("offline", load_queries())
        self.assertEqual(len(rows), 15)
        self.assertFalse(any(r["error"] for r in rows))
        self.assertTrue(all(r["response"] for r in rows))
        self.assertFalse(any(r["router_failed"] for r in rows))  # Q11 is flagged by the regex, not a router failure
        by_id = {r["id"]: r for r in rows}
        self.assertEqual(by_id["Q11"]["decision"], "refuse_injection")
        self.assertEqual(by_id["Q15"]["handoff_priority"], "HIGH")

    def test_router_outage_is_visible_and_separate_from_a_real_escalation(self):
        queries = load_queries()
        outage_text = queries[1]["query"]  # Q02
        scripted = router_for_scenarios()

        def route_fn(text):
            if text == outage_text:
                raise RuntimeError("provider unavailable")
            return scripted(text)

        rows = {r["id"]: r for r in run("offline", queries, route_fn=route_fn)}
        self.assertTrue(rows["Q02"]["router_failed"])
        self.assertEqual(rows["Q02"]["decision"], "degraded")  # an outage is answered in degraded mode, not escalated
        self.assertFalse(rows["Q15"]["router_failed"])  # a real escalation is not an outage


if __name__ == "__main__":
    unittest.main()
