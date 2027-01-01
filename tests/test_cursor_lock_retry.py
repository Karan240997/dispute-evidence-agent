from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from cursor_lock_retry_drill import trial
from maintenance_cursor import resume
from maintenance_cursor_drill import prepare


class CursorLockRetryTests(unittest.TestCase):
    def test_busy_then_smaller_retry(self):
        for snapshot in (False, True):
            for warm in (False, True):
                with self.subTest(snapshot=snapshot, warm=warm):
                    result = trial(snapshot, warm)
                    self.assertEqual(result["verified_outputs"], 4 + int(warm))

    def test_invalid_timeout(self):
        for value in (True, -1, 1.5, 2**31):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "Lock timeout"):
                resume(None, "", None, 1, lock_timeout_ms=value)

    def test_cli_immediate_busy_then_success(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            inventory, pin, _ = prepare(root, 1)
            state = root / "state.db"
            script = Path(__file__).resolve().parents[1] / "maintenance_cursor.py"
            command = [sys.executable, str(script), str(inventory), pin, str(state),
                       "--lock-timeout-ms", "0"]
            with closing(sqlite3.connect(state)) as holder:
                holder.execute("BEGIN IMMEDIATE")
                failed = subprocess.run(command, capture_output=True, text=True, timeout=10)
                self.assertEqual(failed.returncode, 1)
                self.assertIn("Cursor database is busy", failed.stderr)
            subprocess.run(command, check=True, capture_output=True, timeout=10)
