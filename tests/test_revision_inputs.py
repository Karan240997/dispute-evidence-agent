import unittest

from handoff import evidence_inputs


class ReviewInputsTest(unittest.TestCase):
    def test_legacy_capture_reference_and_row_reordering(self):
        before = {"history": [{"id": "a"}, {"id": "b"}],
                  "payments": [{"id": "p", "payment_id": "settled-1"}]}
        newer = dict(before, expected_payment_id="settled-1", history=list(reversed(before["history"])))
        self.assertEqual(evidence_inputs(before), evidence_inputs(newer))
        newer["expected_payment_id"] = "settled-2"
        self.assertNotEqual(evidence_inputs(before), evidence_inputs(newer))
