import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from suspension_delta import compare, publish_delta
from suspension_delta_benchmark import fixture


class AtomicPublicationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.left, self.right, self.report = [self.folder / x for x in ("before", "after", "report")]
        self.previous = b"previous complete report\n"
        self.report.write_bytes(self.previous)
        fixture(self.left, ['a"', "c", "e", "😀"])
        fixture(self.right, ["b", "c", "d", "é"])

    def publish(self):
        publish_delta(self.left, self.right, "demo", "case-001", self.report)

    def check_preserved(self):
        self.assertEqual(self.report.read_bytes(), self.previous)
        self.assertEqual(set(self.folder.iterdir()), {self.left, self.right, self.report})

    def test_matches_ordinary_report_and_replaces_once(self):
        replace = os.replace
        def check_then_replace(source, dest):
            self.assertEqual(self.report.read_bytes(), self.previous)
            self.assertEqual(json.loads(source.read_text()), compare(self.left, self.right, "demo", "case-001"))
            replace(source, dest)
        with patch("suspension_delta.os.replace", side_effect=check_then_replace) as publish:
            self.publish()
            publish.assert_called_once()
        self.assertEqual(json.loads(self.report.read_text())["unchanged_count"], 1)

    def test_late_failure_preserves_previous_or_absent_file(self):
        with self.right.open("a") as stream:
            stream.write('{"type":"complete","count":999}\n')
        with self.assertRaises(ValueError):
            self.publish()
        self.check_preserved()
        self.report.unlink()
        with self.assertRaises(ValueError):
            self.publish()
        self.assertEqual(set(self.folder.iterdir()), {self.left, self.right})

    def test_interrupted_write_and_failed_rename(self):
        for name, error in [("copyfileobj", KeyboardInterrupt()), ("os.replace", OSError("injected"))]:
            with self.subTest(name=name), patch("suspension_delta." + name, side_effect=error):
                with self.assertRaises(type(error)):
                    self.publish()
            self.check_preserved()

    def test_input_aliases_are_rejected(self):
        for original in (self.left, self.right):
            alias = self.folder / "alias"
            alias.hardlink_to(original)
            prior = original.read_bytes()
            for dest in (original, alias):
                with self.assertRaises(ValueError):
                    publish_delta(self.left, self.right, "demo", "case-001", dest)
            self.assertEqual(original.read_bytes(), prior)
            alias.unlink()
