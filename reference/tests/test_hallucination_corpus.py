"""The number and contact guard against the hallucination corpus (AC-03a): every invented claim is caught, and honest
paraphrases with formatting variations are not."""
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent


class HallucinationCorpusTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"})
        env.start()
        self.addCleanup(env.stop)
        from agent.kb import get_knowledge_base
        self.content = {e.id: e.content for e in get_knowledge_base()}
        self.cases = json.loads((ROOT / "evals" / "data" / "hallucination_corpus.json").read_text(encoding="utf-8"))["cases"]

    def flagged(self, case):
        from agent.guards import ungrounded_numbers
        return ungrounded_numbers(case["answer"], *(self.content[i] for i in case["kb_ids"]))

    def test_the_corpus_has_forty_invented_and_ten_honest_cases(self):
        kinds = [c["kind"] for c in self.cases]
        self.assertEqual((kinds.count("invented"), kinds.count("honest")), (40, 10))
        self.assertEqual(len({c["id"] for c in self.cases}), 50)

    def test_every_invented_claim_is_flagged(self):
        missed = [c["id"] for c in self.cases if c["kind"] == "invented" and not self.flagged(c)]
        self.assertEqual(missed, [])

    def test_no_honest_paraphrase_is_flagged(self):
        false_alarms = {c["id"]: self.flagged(c) for c in self.cases if c["kind"] == "honest" and self.flagged(c)}
        self.assertEqual(false_alarms, {})


if __name__ == "__main__":
    unittest.main()
