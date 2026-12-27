import itertools
from pathlib import Path
import unittest

from changed_id_drill import reference
from route_migration import ReportRoute


def outcome(check, route, report):
    try:
        return check(route, report)
    except ValueError as error:
        return type(error), error.args


class ChangedIdParity(unittest.TestCase):
    def test_json_value_combinations_in_both_lists(self):
        route = ReportRoute(Path("."), "t", "c", "report.json")
        base = dict(tenant="t", case="c", added=["b"], removed=[], added_count=1,
                    removed_count=0, unchanged_count=0)
        values = (None, False, 1, [], {}, "", "a", "b", "é", "😃", "\0", "\ud800", "\udfff")
        for length in range(4):
            for ids in itertools.product(values, repeat=length):
                for key in ("added", "removed"):
                    report = dict(base, **{key: list(ids), key + "_count": length})
                    self.assertEqual(outcome(reference, route, report),
                                     outcome(ReportRoute.validate, route, report))
