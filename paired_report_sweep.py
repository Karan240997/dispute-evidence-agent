"""Compare ordinary cursor sweeps with the historical and current ID validators."""
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from unittest.mock import patch

from changed_id_drill import reference
from full_sweep_drill import sweep
from maintenance_cursor import resume
from maintenance_cursor_drill import prepare
from route_migration import ReportRoute


def run_arm(root, source, pin, reports, batch, state_name, validator):
    def page(*args, **kwargs):
        with patch.object(ReportRoute, "validate", validator):
            return resume(*args, **kwargs)

    return sweep(source, pin, root / state_name, reports, False, batch, run_page=page)


def experiment(changed_ids, size=128, batch=16, pairs=4):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        source, pin, reports = prepare(root, size, changed_ids=changed_ids)
        validators = {"reference": reference, "single": ReportRoute.validate}
        trials = []
        for index in range(pairs):
            order = list(validators)
            if index % 2:
                order.reverse()
            receipts, timings = {}, {}
            for name in order:
                receipts[name], timings[name] = run_arm(
                    root, source, pin, reports, batch, f"cursor-{index}-{name}.db",
                    validators[name])
            if receipts["reference"] != receipts["single"]:
                raise AssertionError("Cursor receipts differed between validators")
            trials.append(dict(order=order, arms=timings, receipts=receipts["single"],
                               single_over_reference=timings["single"]["total_ns"]
                               / timings["reference"]["total_ns"]))
        return dict(changed_ids=changed_ids, reports=size, batch=batch, inventory_pin=pin,
                    report_bytes=sum(dest.stat().st_size for dest, _, _ in reports),
                    trials=trials, median_ms={
                        name: median(t["arms"][name]["total_ns"] for t in trials) / 1e6
                        for name in validators})


if __name__ == "__main__":
    print(json.dumps([experiment(n) for n in (8, 2048)], indent=2))
