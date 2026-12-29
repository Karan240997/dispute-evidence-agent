"""Measure the same restored reports in clustered and interleaved pages."""
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from changed_id_drill import reference
from maintenance_cursor_drill import prepare_counts
from paired_report_sweep import run_arm
from route_migration import ReportRoute


def experiment(size=128, batch=16):
    if batch <= 0 or batch % 2 or size <= 0 or size % (2 * batch):
        raise ValueError("Use even page sizes and an even number of complete pages.")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        counts = [8, 2048] * (size // 2)
        original, _, reports = prepare_counts(root, counts)
        lines = original.read_bytes().splitlines(keepends=True)
        layouts = {}
        for name, indices in (("interleaved", range(size)),
                              ("clustered", sorted(range(size), key=counts.__getitem__))):
            path = root / (name + ".jsonl")
            content = b"".join(lines[i] for i in indices)
            path.write_bytes(content)
            large = [counts[i] == 2048 for i in indices]
            layouts[name] = dict(pin=sha256(content).hexdigest(),
                                 large_per_page=[sum(large[i:i+batch])
                                                 for i in range(0, size, batch)], trials=[])
        validators = {"reference": reference, "single": ReportRoute.validate}
        for block in range(4):
            for layout in (list(layouts) if block in (0, 3) else list(reversed(layouts))):
                group = layouts[layout]
                order = list(validators) if block % 2 == 0 else list(reversed(validators))
                timings, receipts = {}, {}
                for arm in order:
                    receipts[arm], timings[arm] = run_arm(
                        root, root / (layout + ".jsonl"), group["pin"], reports, batch,
                        f"{block}-{layout}-{arm}.db", validators[arm])
                    timings[arm]["max_page_ns"] = max(timings[arm]["page_ns"])
                if receipts["reference"] != receipts["single"]:
                    raise AssertionError("Cursor receipts differ within a pair.")
                group["trials"].append(dict(block=block, order=order, arms=timings,
                                            examined=[p["examined"] for p in receipts["single"]]))
        for group in layouts.values():
            trials = group["trials"]
            group["median_ms"] = {arm: median(t["arms"][arm]["total_ns"] for t in trials) / 1e6
                                  for arm in validators}
            group["single_faster_pairs"] = sum(t["arms"]["single"]["total_ns"]
                                               < t["arms"]["reference"]["total_ns"] for t in trials)
        fingerprint = sha256("".join(sorted(pin for _, _, pin in reports)).encode()).hexdigest()
        return dict(size=size, batch=batch, report_set_sha256=fingerprint,
                    total_report_bytes=sum(dest.stat().st_size for dest, _, _ in reports),
                    layouts=layouts)


if __name__ == "__main__":
    print(json.dumps(experiment(), indent=2))
