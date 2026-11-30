import os
import unittest

from evidence import Store
from handoff import ReviewDesk
from handoff_drill import run_drill


class HandoffTest(unittest.TestCase):
    def test_out_of_assignment_denied_before_database_or_evidence_read(self):
        desk = ReviewDesk("unused", "demo-tenant", ["case-001"], Store())
        for action in (desk.propose, desk.saved):
            with self.assertRaises(PermissionError):
                action("case-006", "desk-v1")

    @unittest.skipUnless(os.getenv("REVIEW_DATABASE_URL"), "set REVIEW_DATABASE_URL for PostgreSQL")
    def test_concurrent_redelivery_crash_and_scoped_reopen(self):
        metrics = run_drill(os.environ["REVIEW_DATABASE_URL"])
        self.assertEqual(metrics["rows_after_redelivery"], 1)
        self.assertEqual(metrics["concurrent_insertions"], 1)
