"""Semantic retrieval: off by default, thresholds applied, and a provider failure falls back to keyword search."""
import os
import unittest
from unittest.mock import patch

from agent import embeddings
from agent.kb import get_knowledge_base
from agent.tools import search_kb


class EmbeddingRetrievalTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test", "EMBEDDING_MODEL": "test-embed"})
        env.start()
        self.addCleanup(env.stop)
        self.ids = [e.id for e in get_knowledge_base()]
        embeddings._passages, embeddings._down_until = None, 0.0
        embeddings._query_vector.cache_clear()
        self.addCleanup(embeddings._query_vector.cache_clear)
        self.calls = []

    def fake(self, queries):
        """Passage i is the unit vector e_i; a query is mapped to a chosen vector (dimension = number of entries)."""
        n = len(self.ids)

        def embed(texts, input_type):
            self.calls.append(input_type)
            if input_type == "passage":
                return [[1.0 if j == i else 0.0 for j in range(n)] for i in range(len(texts))]
            return [queries[t] for t in texts]

        return patch("agent.embeddings._embed", side_effect=embed)

    def vec(self, **weights):  # weights by entry id
        return [weights.get(i, 0.0) for i in self.ids]

    def test_disabled_without_a_model_so_search_stays_keyword_only(self):
        with patch.dict(os.environ, {"EMBEDDING_MODEL": ""}), self.fake({}):
            self.assertIsNone(embeddings.semantic_search("fee"))
            self.assertEqual(self.calls, [])

    def test_entries_above_the_floor_and_near_the_best_are_returned(self):
        q = {"forgot password": self.vec(**{"tech-001": 1.0}),
             "mixed": self.vec(**{"tech-001": 0.9, "tech-002": 0.88, "bill-001": 0.5}),  # 0.5 is below 0.9 x best
             "weather": [1.0] * len(self.ids)}  # equally close to every entry: cosine 1/sqrt(17), below the floor
        with self.fake(q):
            self.assertEqual([e.id for e, _ in search_kb("forgot password")], ["tech-001"])
            mixed = [e.id for e, _ in search_kb("mixed")]
            self.assertEqual(mixed, ["tech-001", "tech-002"])
            self.assertEqual(search_kb("weather"), [])  # below the evidence floor: nothing, not the nearest entry

    def test_provider_failure_falls_back_to_keyword_search_and_is_not_retried_at_once(self):
        with patch("agent.embeddings._embed", side_effect=RuntimeError("down")) as embed:
            first = [e.id for e, _ in search_kb("What is the monthly fee for a Classic Checking account?")]
            second = [e.id for e, _ in search_kb("What is the monthly fee for a Classic Checking account?")]
        self.assertEqual(first[0], "bill-001")  # the keyword result
        self.assertEqual(first, second)
        self.assertEqual(embed.call_count, 1)  # the second search skipped the failing service


if __name__ == "__main__":
    unittest.main()
