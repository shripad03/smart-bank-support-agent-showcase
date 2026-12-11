"""Checks that the retrieval set is well formed and still matches the knowledge base and the retrieval baseline."""
import hashlib
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
ROWS_FILE = ROOT / "evals" / "data" / "retrieval_set.json"


class RetrievalSetTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"})
        env.start()
        self.addCleanup(env.stop)
        self.data = json.loads(ROWS_FILE.read_text(encoding="utf-8"))
        self.rows = self.data["rows"]

    def test_size_ids_and_language(self):
        self.assertEqual(len(self.rows), 60)
        self.assertEqual(len({r["id"] for r in self.rows}), 60)
        self.assertTrue(all(r["lang"] in ("en", "es") and r["query"].strip() for r in self.rows))
        self.assertGreaterEqual(sum(r["lang"] == "es" for r in self.rows), 10)
        self.assertGreaterEqual(sum(not r["expected_ids"] for r in self.rows), 7)

    def test_labels_match_the_knowledge_base(self):
        from agent.kb import get_knowledge_base
        kb = get_knowledge_base()
        ids = {e.id for e in kb}
        used = {i for r in self.rows for i in r["expected_ids"]}
        self.assertTrue(used <= ids, used - ids)
        self.assertEqual(used, ids)  # every entry is the right answer for at least one row
        digest = hashlib.sha256(json.dumps([e.model_dump() for e in kb], sort_keys=True).encode()).hexdigest()[:10]
        self.assertEqual(digest, self.data["kb_sha256_10"], "knowledge base changed: relabel the set")

    def test_baseline_rows_match_the_baseline_script(self):
        from eval.baseline_retrieval import PARAPHRASES, SCENARIOS
        scenarios = {q["id"]: q["query"] for q in json.loads(
            (ROOT / "tests" / "test_queries.json").read_text(encoding="utf-8"))["queries"]}
        by_source = {r["source"]: r for r in self.rows if r["kind"].startswith("baseline")}
        self.assertEqual(len(by_source), 25)
        for qid, expected in SCENARIOS.items():
            self.assertEqual(by_source[qid]["query"], scenarios[qid])
            self.assertEqual(set(by_source[qid]["expected_ids"]), expected)
        for pid, text, expected in PARAPHRASES:
            self.assertEqual(by_source[pid]["query"], text)
            self.assertEqual(set(by_source[pid]["expected_ids"]), expected)


if __name__ == "__main__":
    unittest.main()
