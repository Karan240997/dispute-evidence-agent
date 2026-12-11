import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from suspension_delta import compare
from suspension_delta_benchmark import fixture

ROOT = Path(__file__).resolve().parents[1]


class OfflineDeltaTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.left, self.right = Path(folder.name) / "left", Path(folder.name) / "right"
        fixture(self.left, ["a", "é", "😀"])
        fixture(self.right, ["b", "é", "🦉"])

    def cli(self, case="case-001"):
        return subprocess.run(
            [sys.executable, str(ROOT / "suspension_delta.py"), "--case", case, self.left, self.right],
            env={**os.environ, "REVIEW_TENANT": "demo", "REVIEW_CASES": "case-001",
                 "REVIEW_DATABASE_URL": ""}, capture_output=True, text=True)

    def test_unicode_and_empty_comparisons(self):
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["added"], ["b", "🦉"])
        self.assertEqual(report["removed"], ["a", "😀"])
        self.assertEqual(report["unchanged_count"], 1)
        fixture(self.right, [])
        self.assertEqual(len(compare(self.left, self.right, "demo", "case-001")["removed"]), 3)
        fixture(self.left, [])
        self.assertEqual(compare(self.left, self.right, "demo", "case-001")["unchanged_count"], 0)

    def test_invalid_exports_never_print_partial_deltas(self):
        valid = self.right.read_text().splitlines(keepends=True)
        malformed = {
            "NUL ID": [valid[0], json.dumps({"type": "suspension", "child_id": "b\0"}) + "\n", *valid[2:]],
            "bare CR": [line.replace("\n", "\r") for line in valid],
            "no trailer": valid[:-1], "late trailing row": valid + [valid[1]],
            "boolean count": valid[:-1] + ['{"type":"complete","count":true}\n'],
            "bad count": valid[:-1] + ['{"type":"complete","count":5}\n'],
            "duplicate": valid[:2] + valid[1:], "descending": [valid[0], valid[2], valid[1], *valid[3:]],
            "other tenant": [valid[0].replace("demo", "peer"), *valid[1:]],
            "other case": [valid[0].replace("case-001", "case-002"), *valid[1:]],
            "duplicate field": [valid[0], '{"type":"suspension","child_id":"a","child_id":"b"}\n', *valid[2:]],
            "truncated JSON": valid[:-1] + ['{"type":'], "bad version": [valid[0].replace('"version": 1', '"version": true'), *valid[1:]],
        }
        for label, lines in malformed.items():
            with self.subTest(label=label):
                self.right.write_text("".join(lines))
                result = self.cli()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
        self.right.write_text("".join(valid))
        result = self.cli("case-002")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")

    @unittest.skipUnless(os.getenv("REVIEW_DATABASE_URL"), "requires disposable PostgreSQL")
    def test_real_exports_across_redrive_and_insert(self):
        import psycopg
        from correction_inbox import initialize_inbox
        from inbox_drill import CASE, desk
        from notification_redrive import redrive
        from suspension_page_drill import seed
        from suspension_snapshot import export_snapshot
        owner = desk("offline-delta-" + uuid4().hex)
        initialize_inbox(owner.dsn)
        try:
            with psycopg.connect(owner.dsn) as db:
                seed(db, owner.tenant_id, ["a", "b", "c"])
            export_snapshot(owner, CASE, self.left, batch_size=1)
            self.assertEqual(redrive(owner, CASE, "b", 0, "retry", "demo", "Synthetic recovery"), "redriven")
            with psycopg.connect(owner.dsn) as db:
                seed(db, owner.tenant_id, ["é"])
            export_snapshot(owner, CASE, self.right, batch_size=2)
            self.assertEqual(compare(self.left, self.right, owner.tenant_id, CASE),
                             {"tenant": owner.tenant_id, "case": CASE, "added_count": 1, "removed_count": 1,
                              "unchanged_count": 2, "added": ["é"], "removed": ["b"]})
        finally:
            with psycopg.connect(owner.dsn) as db:
                for table in ("analyst_notification_redrives", "analyst_correction_inbox"):
                    db.execute(f"DELETE FROM {table} WHERE tenant_id=%s", (owner.tenant_id,))
