from contextlib import ExitStack
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from suspension_delta import compare, publish_delta
from suspension_delta_benchmark import fixture
from suspension_stages import fcntl, leased_stage, recover, scoped_directory, stage_prefix


@unittest.skipIf(fcntl is None, "requires local POSIX locking")
class LayoutTests(unittest.TestCase):
    def test_upgrade_mixed_recovery_and_rollback(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            before, after, report = [root / name for name in ("before", "after", "report")]
            fixture(before, ["a"])
            fixture(after, ["b"])
            scope = (report, "demo", "case-001")
            self.assertEqual(recover(*scope, layout="scoped")["reclaimed"], 0)
            self.assertEqual(len(list(root.iterdir())), 2)
            for layout in ("shared", "scoped", "shared"):
                publish_delta(before, after, "demo", "case-001", report, stage_layout=layout)
                self.assertEqual(json.loads(report.read_bytes()), compare(before, after, "demo", "case-001"))
            with ExitStack() as stack:
                peers = [(root / "other", "demo", "case-001"), (report, "peer", "case-001"), (report, "demo", "case-002")]
                paths = [stack.enter_context(leased_stage(*other, "scoped"))[0] for other in peers]
                for layout in ("shared", "scoped"):
                    path, _ = stack.enter_context(leased_stage(*scope, layout))
                    paths.append(path)
                    (path.parent / (stage_prefix(*scope) + "a"*32)).write_bytes(b"dead")
                self.assertEqual(recover(*scope), {"reclaimed": 2, "active": 2, "logical_bytes": 8})
                self.assertTrue(all(path.is_file() for path in paths))
                self.assertEqual(recover(*scope)["reclaimed"], 0)

    def test_scope_directory_substitution_is_rejected(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            scope = (root / "report", "demo", "c")
            scoped = scoped_directory(*scope, create=True)
            scoped.rmdir()
            target = root / "outside"
            target.mkdir(mode=0o700)
            scoped.symlink_to(target, target_is_directory=True)
            with self.assertRaises(ValueError):
                recover(*scope, layout="scoped")
            with self.assertRaises(ValueError), leased_stage(*scope, "scoped"):
                self.fail("Unexpected stage")
            self.assertEqual(list(target.iterdir()), [])
