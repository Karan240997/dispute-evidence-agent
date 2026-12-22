from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from multiprocessing import get_context
import os
from pathlib import Path
import signal
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from archive_restore import verify
from maintenance_cursor import resume
from maintenance_cursor_drill import prepare
from restore_maintenance import retire_batch


def crash_before_commit(inventory, pin, state):
    def stop(*args):
        retire_batch(*args)
        os.kill(os.getpid(), signal.SIGKILL)
    with patch("maintenance_cursor.retire_batch", stop):
        resume(inventory, pin, state, 2, snapshot=True)


class SnapshotTests(unittest.TestCase):
    def test_resume_legacy_cursor_and_concurrent_workers(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, pin, reports = prepare(root, 12)
            db = root / "cursor"
            resume(path, pin, db, 2)
            with ThreadPoolExecutor(max_workers=3) as workers:
                pages = list(workers.map(lambda _: resume(path, pin, db, 3, snapshot=True), range(3)))
            self.assertEqual(sorted(page["examined"] for page in pages), [5, 8, 11])
            self.assertTrue(resume(path, pin, db, 3)["complete"])
            for dest, route, digest in reports:
                verify(dest.read_bytes(), route, digest)

    def test_pin_failure_and_source_replacement(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, pin, _ = prepare(root, 3)
            db = root / "cursor"
            with self.assertRaisesRegex(ValueError, "bytes differ"):
                resume(path, "wrong", db, 1, snapshot=True)
            resume(path, pin, db, 1, snapshot=True)
            replacement = root / "replacement"
            replacement.write_bytes(path.read_bytes())
            replacement.replace(path)
            with self.assertRaisesRegex(ValueError, "changed"):
                resume(path, pin, db, 1, snapshot=True)
            self.assertEqual(resume(path, pin, db, 1)["examined"], 2)

    def test_restart_after_first_import_and_filesystem_cleanup(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, pin, reports = prepare(root, 4)
            db = root / "cursor"
            worker = get_context("spawn").Process(target=crash_before_commit, args=(path, pin, db))
            worker.start()
            worker.join(30)
            if worker.is_alive():
                worker.kill()
                worker.join()
                self.fail("Worker did not reach the crash boundary")
            self.assertEqual(worker.exitcode, -signal.SIGKILL)
            self.assertEqual(resume(path, pin, db, 2, snapshot=True)["batch"]["absent"], 2)
            self.assertTrue(resume(path, pin, db, 2, snapshot=True)["complete"])
            for dest, route, digest in reports:
                verify(dest.read_bytes(), route, digest)

    def test_empty_snapshot(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "empty"
            source.touch()
            self.assertTrue(resume(source, sha256(b"").hexdigest(), root / "cursor", 4,
                                   snapshot=True)["complete"])
