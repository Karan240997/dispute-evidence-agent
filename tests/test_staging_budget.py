import errno
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from suspension_delta import compare, publish_delta, StagedWriter
from suspension_delta_benchmark import fixture, ROOT


class StagingBudgetTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.before, self.after, self.report = (self.folder / x for x in ("before", "after", "report"))
        fixture(self.before, ["old-0", "old-1", "old-é"])
        fixture(self.after, ["new-0", "new-1", "new-😀"])
        publish_delta(self.before, self.before, "demo", "case-001", self.report)
        self.prior = self.report.read_bytes()

    def check_previous(self):
        self.assertEqual(self.report.read_bytes(), self.prior)
        self.assertEqual(set(self.folder.iterdir()), {self.before, self.after, self.report})

    def verify_retry(self, cap=None):
        measured = publish_delta(self.before, self.after, "demo", "case-001", self.report, cap)
        self.assertEqual(json.loads(self.report.read_text()), compare(self.before, self.after, "demo", "case-001"))
        self.assertEqual(measured["staged_report_bytes"], self.report.stat().st_size)
        expected_spool = ",".join(json.dumps(x) for x in ["old-0", "old-1", "old-é"])
        self.assertEqual(measured["removal_spool_bytes"], len(expected_spool.encode()))
        return measured

    def test_exact_limit_and_unicode(self):
        measured = self.verify_retry()
        peak = measured["peak_staging_bytes"]
        self.assertEqual(peak, measured["removal_spool_bytes"] + measured["staged_report_bytes"])
        self.report.write_bytes(self.prior)
        for invalid in (0, peak - 1, -1, True):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                publish_delta(self.before, self.after, "demo", "case-001", self.report, invalid)
            self.check_previous()
        self.assertEqual(measured, self.verify_retry(peak))

    def test_cli_failure_returns_empty_stdout(self):
        args = [sys.executable, str(ROOT / "suspension_delta.py"), "--case", "case-001",
                "--max-staging-bytes", "1", str(self.before), str(self.after)]
        for output in ([], ["--output", str(self.report)]):
            with self.subTest(output=output):
                result = subprocess.run(args + output, capture_output=True,
                                        env={**os.environ, "REVIEW_TENANT": "demo", "REVIEW_CASES": "case-001"})
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, b"")
                self.check_previous()

    @unittest.skipUnless(Path("/dev/full").exists(), "requires a Linux full device")
    def test_kernel_no_space_during_three_write_phases(self):
        phases = {"stage additions": '"new-1"', "spool removals": '"old-1"',
                  "copy removal spool": ','.join(json.dumps(x) for x in ["old-0", "old-1", "old-é"])}
        write = StagedWriter.write
        for phase, marker in phases.items():
            def fail_at_marker(writer, text):
                if text == marker:
                    # Only this one real write targets the kernel's always-full device.
                    with open("/dev/full", "wb", buffering=0) as full:
                        full.write(text.encode("utf-8"))
                return write(writer, text)

            with self.subTest(phase=phase), patch.object(StagedWriter, "write", fail_at_marker):
                with self.assertRaises(OSError) as failure:
                    publish_delta(self.before, self.after, "demo", "case-001", self.report)
                self.assertEqual(failure.exception.errno, errno.ENOSPC)
                self.check_previous()
            self.verify_retry()
            self.report.write_bytes(self.prior)
