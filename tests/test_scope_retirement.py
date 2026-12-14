import json
import os
import errno
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from suspension_delta import publish_delta
from suspension_delta_benchmark import fixture
from suspension_stages import fcntl, leased_stage, recover, recovery_batches, retire_empty, scoped_directory, stage_prefix


@unittest.skipIf(fcntl is None, "requires local advisory locks")
class RetirementTests(unittest.TestCase):
    def test_old_directory_fd_and_orphan_compatibility(self):
        with TemporaryDirectory() as folder:
            scope = (Path(folder) / "report", "demo", "c")
            old = scoped_directory(*scope, create=True, legacy=True)
            fd = os.open(old, os.O_RDONLY | os.O_DIRECTORY)
            try:
                with leased_stage(*scope, "scoped"):
                    self.assertEqual(retire_empty(*scope), "nonempty")
                self.assertEqual(retire_empty(*scope), "retired")
                self.assertTrue(os.path.samestat(old.stat(), os.fstat(fd)))
                child = old / (stage_prefix(*scope) + "a" * 32)
                child.write_bytes(b"old")
                self.assertEqual(recover(*scope)["logical_bytes"], 3)
                self.assertEqual(retire_empty(*scope), "absent")
                self.assertTrue(old.is_dir())
            finally:
                os.close(fd)

    def test_paused_pass_can_finish_after_directory_recreation(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            scope = (root / "report", "demo", "case-001")
            directory = scoped_directory(*scope, create=True)
            prefix = stage_prefix(*scope)
            paths = [directory / (prefix + f"{i:032x}") for i in range(3)]
            for path in paths:
                path.write_bytes(b"old")
            scan = recovery_batches(*scope, 1, "scoped")
            self.assertEqual(next(scan)["reclaimed"], 1)
            self.assertEqual(retire_empty(*scope), "nonempty")
            self.assertEqual(recover(*scope)["reclaimed"], 2)
            self.assertEqual(retire_empty(*scope), "retired")
            scoped_directory(*scope, create=True)
            for path in paths:
                path.write_bytes(b"new")
            self.assertEqual(sum(b["reclaimed"] for b in scan), 0)
            self.assertEqual(recover(*scope)["reclaimed"], 3)
            self.assertEqual(retire_empty(*scope), "retired")
            before = root / "before"
            fixture(before, ["x"])
            # The fixture tenant/case and output all pass through the public exporter.
            publish_delta(before, before, "demo", "case-001", scope[0], stage_layout="scoped")
            self.assertEqual(json.loads(scope[0].read_bytes())["unchanged_count"], 1)

    def test_retire_while_separate_cli_publisher_is_waiting(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            fifo, after, report = [root / name for name in ("fifo", "after", "report")]
            os.mkfifo(fifo)
            fixture(after, ["x"])
            env = {**os.environ, "REVIEW_TENANT": "demo", "REVIEW_CASES": "case-001"}
            cli = [sys.executable, "suspension_stages.py", "--case", "case-001", "--output", report, "--retire-empty"]
            with subprocess.Popen([sys.executable, "suspension_delta.py", "--case", "case-001",
                                   "--stage-layout", "scoped", "--output", report, fifo, after], env=env) as writer:
                try:
                    deadline = time.monotonic() + 10
                    while True:
                        try:
                            fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
                            break
                        except OSError as error:
                            if error.errno != errno.ENXIO or writer.poll() is not None or time.monotonic() > deadline:
                                raise
                            time.sleep(.01)
                    with os.fdopen(fd, "wb") as feed:
                        self.assertEqual(json.loads(subprocess.check_output(cli, env=env))["retirement"], "nonempty")
                        feed.write(after.read_bytes())
                    self.assertEqual(writer.wait(timeout=10), 0)
                finally:
                    if writer.poll() is None:
                        writer.kill()
            self.assertEqual(json.loads(report.read_bytes())["unchanged_count"], 1)
            self.assertEqual(json.loads(subprocess.check_output(cli, env=env))["retirement"], "retired")
