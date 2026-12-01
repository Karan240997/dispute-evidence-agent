import json
import os
from pathlib import Path
import unittest

from evaluate_decisions import evaluate


class DecisionChallengeTest(unittest.TestCase):
    def test_frozen_category_outputs(self):
        result = evaluate(os.getenv("REVIEW_DATABASE_URL"))
        expected_file = Path(__file__).resolve().parents[1] / "docs/evidence/decision-challenge.json"
        expected = json.loads(expected_file.read_text())
        if not os.getenv("REVIEW_DATABASE_URL"):
            self.assertIsNone(result["postgresql"])
            expected["postgresql"] = None
        self.assertEqual(result, expected)
        self.assertEqual(result["failed_cases"], [])
        self.assertEqual(set(result["by_category"]), {
            "corrected_amounts", "changed_policies", "missing_evidence", "tenant_collisions"
        })
        for counts in result["by_category"].values():
            self.assertEqual(counts["coverage_drafts_over_cases"][1], 8)


if __name__ == "__main__":
    unittest.main()
