import base64
import json
import unittest
from unittest.mock import Mock

from suspended_notifications import list_suspended, read_cursor


class SuspensionPageTests(unittest.TestCase):
    def test_scoped_cursor_and_invalid_inputs(self):
        raw = json.dumps(['suspensions-v1','tenant','case','ä']).encode()
        token = base64.urlsafe_b64encode(raw).decode()
        self.assertEqual(read_cursor(token,'tenant','case'), 'ä')
        for bad, tenant, case in [(token,'peer','case'), (token,'tenant','other'),
                                  ('!','tenant','case'), ('e30=','tenant','case')]:
            with self.assertRaises(ValueError):
                read_cursor(bad,tenant,case)

    def test_bad_limit_and_unassigned_case_are_denied_before_read(self):
        desk = Mock()
        for limit in (-1, 0, 101, True):
            with self.assertRaises(ValueError):
                list_suspended(desk, 'assigned', limit)
        desk.authorize.side_effect = PermissionError()
        with self.assertRaises(PermissionError):
            list_suspended(desk, 'unassigned', 10)
