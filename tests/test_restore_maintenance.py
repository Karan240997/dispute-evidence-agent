from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from archive_restore import RESTORE_SCOPE, restore_stage
from late_review_drill import fixture
from restore_maintenance import retire_batch, retire_verified
from restore_maintenance_drill import trial
from suspension_stages import scoped_directory


class RestoreMaintenanceTests(unittest.TestCase):
    def test_bounded_batches(self):
        self.assertEqual(trial(4, 3)["batch_sizes"], [3, 1])
        with self.assertRaises(ValueError):
            retire_batch(iter(()), 0)

    def test_invalid_assignment_preserves_scope(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            route = fixture(root / "review", "a", 1)
            wrong = replace(route, case="b")
            out = root / "offline"
            content = route.path("v1").read_bytes()
            out.write_bytes(content)
            folder = scoped_directory(out, RESTORE_SCOPE, wrong.digest, create=True)
            self.assertEqual(retire_verified(wrong, out, sha256(content).hexdigest()), "invalid")
            self.assertTrue(folder.is_dir())

    def test_retire_during_writer_initialization(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            route = fixture(base / "review", "case", 2)
            output = base / "offline"
            output.write_bytes(route.path("v1").read_bytes())
            digest = sha256(output.read_bytes()).hexdigest()
            created, proceed, finished, release = (Event() for _ in range(4))
            def pause(*args, **kwargs):
                folder = scoped_directory(*args, **kwargs)
                if kwargs.get("create"):
                    created.set()
                    if not proceed.wait(5):
                        raise TimeoutError()
                return folder

            def writer():
                with restore_stage(output, route):
                    finished.set()
                    if not release.wait(5):
                        raise TimeoutError()

            with patch("suspension_stages.scoped_directory", pause), ThreadPoolExecutor() as pool:
                job = pool.submit(writer)
                try:
                    self.assertTrue(created.wait(5))
                    cleanup = pool.submit(retire_verified, route, output, digest)
                    proceed.set()
                    self.assertTrue(finished.wait(5))
                    self.assertEqual(cleanup.result(5), "nonempty")
                finally:
                    proceed.set()
                    release.set()
                job.result()
            self.assertEqual(retire_verified(route, output, digest), "retired")
            self.assertEqual(retire_verified(route, output, digest), "absent")
