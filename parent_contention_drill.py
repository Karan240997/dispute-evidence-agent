"""Count verified scoped publications and time their parent flock across a fixed workload."""
import argparse
from collections import Counter
import json
import math
import multiprocessing
import os
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

import suspension_stages as stages
from suspension_delta import publish_delta
from suspension_delta_benchmark import fixture

TOTAL = 96
SCOPE = ("demo", "case-001")


def expected(worker):
    return {"tenant": SCOPE[0], "case": SCOPE[1], "added": [f"new-{worker}"],
            "removed": [f"old-{worker}"], "added_count": 1, "removed_count": 1, "unchanged_count": 1}


def publish(root, worker, workers, reports, barrier):
    before, after = root / f"before-{worker}", root / f"after-{worker}"
    fixture(before, [f"old-{worker}", "shared"])
    fixture(after, [f"new-{worker}", "shared"])
    wanted = expected(worker)
    parent_ids = {}
    for directory in {report.parent for report in reports}:
        info = directory.stat()
        parent_ids[(info.st_dev, info.st_ino)] = directory.name
    acquisitions = Counter()
    real_flock = stages.fcntl.flock
    real_replace = os.replace
    waits = []
    installed = 0

    def timed_flock(fd, operation):
        info = os.fstat(fd)
        parent = parent_ids.get((info.st_dev, info.st_ino))
        if parent is None:
            return real_flock(fd, operation)
        start = perf_counter_ns()
        real_flock(fd, operation)
        waits.append(perf_counter_ns() - start)
        acquisitions[parent] += 1

    def checked_replace(source, target):
        nonlocal installed
        with source.open("rb") as inode:
            real_replace(source, target)
            if json.load(inode) != wanted:
                raise AssertionError("Installed inode differs from worker inputs.")
        installed += 1

    with patch.object(stages.fcntl, "flock", timed_flock), patch.object(os, "replace", checked_replace):
        for turn in range(TOTAL // workers):
            report = reports[turn * workers + worker]
            barrier.wait(timeout=30)
            if turn == 0:
                first = perf_counter_ns()
            publish_delta(before, after, *SCOPE, report, stage_layout="scoped")
        last = perf_counter_ns()
    if len(waits) != installed or installed != TOTAL // workers:
        raise AssertionError("Expected one parent acquisition and one verified inode per call.")
    (root / f"result-{worker}").write_text(json.dumps([first, last, waits, installed, acquisitions]))


def retire(root, workers, reports, barrier):
    statuses = Counter()
    intervals = []
    for turn in range(TOTAL // workers):
        barrier.wait(timeout=30)
        for worker in range(workers):
            report = reports[turn * workers + worker]
            start = perf_counter_ns()
            statuses[stages.retire_empty(report, *SCOPE)] += 1
            intervals.append((start, perf_counter_ns()))
    (root / "retirement").write_text(json.dumps([statuses, intervals]))


def cell(workers, scopes, with_retirement):
    with TemporaryDirectory() as folder:
        root = Path(folder)
        reports = [root / f"report-{index % scopes}" for index in range(TOTAL)]
        result = run_workload(root, workers, reports, with_retirement)
        del result["parent_acquisitions"]
        return result


def run_workload(root, workers, reports, with_retirement):
    ctx = multiprocessing.get_context("fork")
    for report in set(reports):
        stages.scoped_directory(report, *SCOPE, create=True)
    barrier = ctx.Barrier(workers + int(with_retirement))
    processes = [ctx.Process(target=publish, args=(root, i, workers, reports, barrier)) for i in range(workers)]
    if with_retirement:
        processes.append(ctx.Process(target=retire, args=(root, workers, reports, barrier)))
    try:
        for process in processes:
            process.start()
        for process in processes:
            process.join(60)
            if process.exitcode != 0:
                raise RuntimeError(f"Child {process.pid} failed or timed out: {process.exitcode}")
    finally:
        for process in processes:
            if process.is_alive():
                process.kill()
            if process.pid is not None:
                process.join()
    samples = [json.loads((root / f"result-{i}").read_text()) for i in range(workers)]
    first, last = min(s[0] for s in samples), max(s[1] for s in samples)
    waits = sorted(w for s in samples for w in s[2])
    verified = sum(s[3] for s in samples)
    if len(waits) != TOTAL or verified != TOTAL:
        raise AssertionError("Lost publications or lock timings.")
    acquisitions = Counter()
    for sample in samples:
        acquisitions.update(sample[4])
    if acquisitions != Counter(report.parent.name for report in reports):
        raise AssertionError("Timed parent acquisitions differ from scheduled publications.")
    for report in set(reports):
        possible = {index % workers for index, scheduled in enumerate(reports) if scheduled == report}
        if json.loads(report.read_text()) not in [expected(i) for i in possible]:
            raise AssertionError("Unexpected final report for scope.")
    if list(root.rglob(".delta-v1-*")):
        raise AssertionError("Residual stage after publication.")
    statuses, intervals = json.loads((root / "retirement").read_text()) if with_retirement else ({}, [])
    if sum(statuses.values()) != TOTAL * int(with_retirement):
        raise AssertionError("Retirement attempt count differs.")
    return {"workers": workers, "scopes": len(set(reports)), "parent_acquisitions": dict(sorted(acquisitions.items())), "retirement": with_retirement,
            "verified": verified, "retire_statuses": statuses,
            "retirements_overlapping_publisher_span": sum(a <= last and b >= first for a, b in intervals),
            "parent_wait_p50_us": round(median(waits)/1000, 3),
            "parent_wait_p95_us": round(waits[math.ceil(.95*len(waits))-1]/1000, 3),
            "publisher_span_ms": round((last-first)/1e6, 3)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true", help="Run one four-process, sixteen-scope pair.")
    args = parser.parse_args()
    records = []
    for trial in range(1 if args.smoke else 3):
        for worker_count in ((4,) if args.smoke else (1, 4, 8)):
            for scope_count in ((16,) if args.smoke else (1, 16)):
                for contention in ((True, False) if trial % 2 else (False, True)):
                    records.append({"trial": trial+1, **cell(worker_count, scope_count, contention)})
    print(json.dumps(records, indent=2))
