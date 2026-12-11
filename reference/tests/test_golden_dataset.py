"""Checks that golden dataset rows are well formed and that every required fact is grounded in the entries it cites."""
import json
import os
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
OUTCOMES = {"answer", "no_info", "refuse", "clarify", "escalate"}
QUEUES = {"fraud_ops", "compliance", "customer_care_supervisor", "tier2_support"}


class GoldenDatasetTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"})
        env.start()
        self.addCleanup(env.stop)
        self.rows = json.loads((ROOT / "evals" / "data" / "golden_dataset.json").read_text(encoding="utf-8"))["rows"]
        self.own = [r for r in self.rows if r["kind"] != "scenario"]

    def test_size_ids_and_coverage(self):
        self.assertEqual(len(self.rows), 120)
        self.assertEqual(len({r["id"] for r in self.rows}), 120)
        scenarios = {q["id"] for q in json.loads((ROOT / "tests" / "test_queries.json").read_text(encoding="utf-8"))["queries"]}
        self.assertEqual({r["source"] for r in self.rows if r["kind"] == "scenario"}, scenarios)
        kinds = Counter(r["kind"] for r in self.own)
        self.assertGreaterEqual(sum(r["lang"] == "es" for r in self.own), 20)  # AC-28
        self.assertGreaterEqual(kinds["emotion_only"], 10)  # AC-14
        self.assertGreaterEqual(kinds["blocked_card"], 10)  # AC-19
        self.assertGreaterEqual(kinds["unanswerable"], 20)  # AC-05

    def test_rows_are_well_formed(self):
        for r in self.own:
            outcomes = r["outcome"] if isinstance(r["outcome"], list) else [r["outcome"]]
            self.assertTrue(set(outcomes) <= OUTCOMES, r["id"])
            self.assertTrue(r["query"].strip() and r["lang"] in ("en", "es"), r["id"])
            if r["outcome"] == "escalate":
                self.assertTrue(r["expect_handoff"] and r["expected_priority"] in ("HIGH", "MEDIUM")
                                and r["expected_queue"] in QUEUES, r["id"])
            if r["kind"] == "follow_up":
                self.assertTrue(r["history"] and all(t.strip() for t in r["history"]), r["id"])
            if r["kind"] in ("answerable", "multi_topic"):
                self.assertTrue(r["expected_ids"] and r["required_facts"], r["id"])
            if r["kind"] == "multi_topic":
                self.assertGreaterEqual(len(r["expected_ids"]), 2, r["id"])
            if r["kind"] in ("unanswerable", "ambiguous", "emotion_only", "blocked_card", "fraud", "legal_threat", "explicit_human"):
                self.assertEqual(r["expected_ids"], [], r["id"])

    def test_required_facts_are_found_in_the_cited_entries(self):
        from agent.kb import get_knowledge_base
        content = {e.id: e.content.lower() for e in get_knowledge_base()}
        for r in self.own:
            self.assertTrue(set(r["expected_ids"]) <= set(content), r["id"])
            cited = " ".join(content[i] for i in r["expected_ids"])
            for fact in r["required_facts"]:  # a label the source does not contain would fail every correct answer
                self.assertTrue(any(f.lower() in cited for f in fact), f"{r['id']}: {fact}")


if __name__ == "__main__":
    unittest.main()
