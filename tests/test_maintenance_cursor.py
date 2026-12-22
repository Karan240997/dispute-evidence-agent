from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from maintenance_cursor import resume
from maintenance_cursor_drill import prepare, trial


class CursorTests(unittest.TestCase):
    def test_crash_boundary(self):
        for phase in ("before", "after"):
            with self.subTest(phase=phase):
                trial(8, phase)

    def test_concurrent_pages_and_changed_inventory(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, pin, _ = prepare(root, 12)
            state = root / "state.db"
            with ThreadPoolExecutor(max_workers=4) as pool:
                pages = list(pool.map(lambda _: resume(path, pin, state, 3), range(4)))
            self.assertEqual(sorted(p["examined"] for p in pages), [3, 6, 9, 12])
            self.assertEqual(sum(p["batch"]["retired"] for p in pages), 12)
            done = resume(path, pin, state, 3)
            self.assertTrue(done["complete"])
            self.assertEqual(done["batch"]["examined"], 0)
            original = path.read_bytes()
            path.write_bytes(original + original[:original.index(b"\n")+1])
            with self.assertRaisesRegex(ValueError, "bytes differ"):
                resume(path, pin, state, 3)
            with self.assertRaisesRegex(ValueError, "another inventory"):
                resume(path, sha256(path.read_bytes()).hexdigest(), state, 3)
            path.write_bytes(original)
            self.assertEqual(resume(path, pin, state, 3), done)

    def test_empty_and_relative_paths(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "inventory"
            path.write_bytes(b"")
            page = resume(path, sha256(b"").hexdigest(), root / "empty.db", 2)
            self.assertTrue(page["complete"])
            path.write_text('{"root":".","destination":"out","tenant":"t","case":"c","name":"r","late":"x"}')
            with self.assertRaisesRegex(ValueError, "absolute"):
                resume(path, sha256(path.read_bytes()).hexdigest(), root / "other.db", 1)
