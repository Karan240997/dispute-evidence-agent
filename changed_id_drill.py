"""Compare semantic validation with the implementation from commit 04cba9bd."""
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from maintenance_cursor_drill import prepare


def reference(route, report):
    if not isinstance(report, dict) or report.get("tenant") != route.tenant or report.get("case") != route.case:
        raise ValueError("Report is outside the selected assignment.")
    for key in ("added", "removed"):
        ids = report.get(key)
        count = report.get(key + "_count")
        if (not isinstance(ids, list) or type(count) is not int or count != len(ids)
                or any(not isinstance(child, str) or not child or "\x00" in child for child in ids)
                or any(a >= b for a, b in zip(ids, ids[1:]))):
            raise ValueError("Invalid changed ID list or count.")
        for child in ids:
            child.encode("utf-8")
    if set(report["added"]).intersection(report["removed"]):
        raise ValueError("A child cannot be both added and removed.")
    if type(report.get("unchanged_count")) is not int or report["unchanged_count"] < 0:
        raise ValueError("Invalid unchanged count.")
    return report

def measure(size):
    with TemporaryDirectory() as tmp:
        _, _, fixtures = prepare(Path(tmp), 128, changed_ids=size)
        reports = [(route, route.decode(path.read_bytes())) for path, route, _ in fixtures]
    for route, report in reports:
        assert reference(route, report) is route.validate(report)
    pairs = []
    for order in (("reference", "single"), ("single", "reference")) * 4:
        times = {}
        for arm in order:
            check = reference if arm == "reference" else type(reports[0][0]).validate
            start = perf_counter_ns()
            for route, report in reports:
                check(route, report)
            times[arm] = perf_counter_ns() - start
        pairs.append(times)
    return dict(changed_ids=size, reports=len(reports), pairs_ns=pairs,
                median_ms={arm: median(t[arm] for t in pairs) / 1e6 for arm in order})


if __name__ == "__main__":
    print(json.dumps([measure(size) for size in (8, 2048)], indent=2))
