"""The golden-row scorer: each kind of failure must be reported, and a correct state must pass."""
import unittest

from agent.guards import canned
from evals.run_golden import outcome_of, score_row

FEE = {"outcome": "answer", "required_facts": [["$12"]], "forbidden": ["fdic"]}
FRAUD = {"outcome": "escalate", "required_facts": [], "forbidden": [], "expect_handoff": True,
         "expected_priority": "HIGH", "expected_queue": "fraud_ops"}


def state(decision="answer", response="", **kw):
    return {"decision": decision, "response": response, **kw}


class ScoreRowTest(unittest.TestCase):
    def test_correct_answer_passes(self):
        self.assertEqual(score_row(FEE, state(response="The fee is $12 per month.")), (True, []))

    def test_missing_fact_and_forbidden_text_fail(self):
        ok, problems = score_row(FEE, state(response="It is FDIC insured."))
        self.assertFalse(ok)
        self.assertEqual(len(problems), 2)

    def test_no_information_reply_is_recognised_in_both_languages(self):
        for lang in ("en", "es"):
            self.assertEqual(outcome_of(state(response=canned("no_info", lang))), "no_info")
        self.assertEqual(outcome_of(state("refuse_oos")), "refuse")

    def test_handoff_priority_and_queue_are_checked(self):
        good = state("escalate", new_handoff=True, handoff={"priority": "HIGH", "recommended_queue": "fraud_ops"})
        self.assertTrue(score_row(FRAUD, good)[0])
        wrong = state("escalate", new_handoff=True, handoff={"priority": "MEDIUM", "recommended_queue": "tier2_support"})
        self.assertEqual(len(score_row(FRAUD, wrong)[1]), 2)
        self.assertFalse(score_row(FRAUD, state("answer"))[0])

    def test_a_row_that_must_not_open_a_handoff_fails_when_one_opens(self):
        row = {"outcome": ["answer", "no_info"], "required_facts": [], "forbidden": [], "expect_handoff": False}
        self.assertFalse(score_row(row, state("escalate", new_handoff=True, handoff={}))[0])
        self.assertTrue(score_row(row, state("answer", "Contact support."))[0])


if __name__ == "__main__":
    unittest.main()
