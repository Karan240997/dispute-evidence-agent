from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from archive_restore import RESTORE_SCOPE, recover_restore
from archive_restore_crash_drill import trial
from route_migration import ReportRoute
from suspension_stages import scoped_directory, stage_prefix


class RestoreRecoveryTests(unittest.TestCase):
    def test_interruption_before_and_after_publication(self):
        for phase in ("before", "after"):
            with self.subTest(phase=phase):
                self.assertEqual(trial(5, phase)["reclaimed"], 1)

    def test_recovery_preserves_an_unrelated_hard_link_and_other_case(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            route = ReportRoute(root / "reviews", "demo", "case-1", "report")
            out = root / "offline.json"
            stage_dir = scoped_directory(out, RESTORE_SCOPE, route.digest, create=True)
            orphan = stage_dir / (stage_prefix(out, RESTORE_SCOPE, route.digest) + "f" * 32)
            orphan.write_bytes(b"synthetic")
            alias = root / "unrelated"
            os.link(orphan, alias)
            self.assertEqual(recover_restore(route, out)["reclaimed"], 0)
            alias.unlink()
            self.assertEqual(recover_restore(replace(route, case="case-2"), out)["reclaimed"], 0)
            self.assertEqual(recover_restore(route, out)["reclaimed"], 1)
