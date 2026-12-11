"""Spanish coverage (AC-28): every fixed customer-facing text exists in English and Spanish, including the handoff line."""
import unittest

from agent.escalation import PRIORITY_ES, REASON_LABEL, REASON_LABEL_ES, handoff_line
from agent.guards import CANNED
from agent.policy import REASON_WEIGHTS


class SpanishCoverageTest(unittest.TestCase):
    def test_every_fixed_text_exists_in_both_languages(self):
        missing = [key for key, texts in CANNED.items() if not texts.get("en", "").strip() or not texts.get("es", "").strip()]
        self.assertEqual(missing, [])

    def test_every_handoff_reason_has_a_spanish_label(self):
        self.assertEqual(set(REASON_LABEL_ES), set(REASON_LABEL))
        self.assertTrue(set(REASON_WEIGHTS) <= set(REASON_LABEL_ES))
        self.assertEqual(set(PRIORITY_ES), {"HIGH", "MEDIUM", "LOW"})

    def test_the_handoff_line_follows_the_customers_language(self):
        payload = {"handoff_id": "HND-1", "priority": "HIGH", "reason": "ACTIVE_FRAUD"}
        self.assertEqual(handoff_line({**payload, "language": "es"}),
                         "[Caso HND-1 | Prioridad ALTA | Motivo: posible actividad no autorizada]")
        self.assertEqual(handoff_line({**payload, "language": "en"}),
                         "[Handoff HND-1 | Priority HIGH | Reason: possible unauthorized activity]")


if __name__ == "__main__":
    unittest.main()
