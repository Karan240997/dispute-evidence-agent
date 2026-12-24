"""Replay identical inventory shapes with different sizes of approved reports."""
import json
from statistics import median

from full_sweep_drill import experiment


def compare(assignments=128, batch=16, sizes=(8, 256, 2048)):
    runs = []
    for order in (sizes, sizes[::-1]):
        for count in order:
            run = experiment(assignments, (batch,), changed_ids=count)
            runs.append(dict(changed_ids=count, **run))

    assert len({run["inventory_bytes"] for run in runs}) == 1
    summaries = []
    for count in sizes:
        matching = [run for run in runs if run["changed_ids"] == count]
        sizes_in_bytes = {run["report_bytes"] for run in matching}
        assert len(sizes_in_bytes) == 1
        pairs = [trial["arms"] for run in matching for trial in run["trials"]]
        medians = {mode: median(arm[mode]["total_ns"] for arm in pairs) / 1e6
                   for mode in ("full", "snapshot")}
        summaries.append(dict(changed_ids=count, report_bytes=sizes_in_bytes.pop(),
                              median_ms=medians, snapshot_over_full=[
                                  arm["snapshot"]["total_ns"] / arm["full"]["total_ns"]
                                  for arm in pairs]))
    return dict(summary=summaries, runs=runs)


if __name__ == "__main__":
    print(json.dumps(compare(), indent=2))
