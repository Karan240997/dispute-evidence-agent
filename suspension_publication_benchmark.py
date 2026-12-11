"""Measure the ordinary and atomic CLI reports on paired synthetic Linux workloads."""
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from suspension_delta_benchmark import fixture, ROOT

# Run the real CLI and read its own Linux high-water mark before the process exits.
MEASURE = """
import runpy, sys
from pathlib import Path
rss_path = Path(sys.argv.pop(1))
sys.argv.pop(0)
runpy.run_path(sys.argv[0], run_name="__main__")
with open("/proc/self/status") as status:
    for line in status:
        if line.startswith("VmHWM:"):
            rss_path.write_text(line)
            break
"""


def trial(mode, before, after, target, expected):
    rss = target.with_suffix(".rss")
    rss.unlink(missing_ok=True)
    args = [sys.executable, "-c", MEASURE, str(rss), str(ROOT / "suspension_delta.py"),
            "--case", "case-001", str(before), str(after)]
    if mode == "atomic":
        args.extend(["--output", str(target)])
    start = perf_counter()
    with open(target if mode == "stdout" else os.devnull, "wb") as sink:
        subprocess.run(args, check=True, stdout=sink,
                       env={**os.environ, "REVIEW_CASES": "case-001", "REVIEW_TENANT": "demo"})
    wall_ms = round(1000 * (perf_counter() - start), 3)
    if json.loads(target.read_text()) != expected:
        raise AssertionError("Report differs from expected counts or IDs.")
    field, value, unit = rss.read_text().split()
    if field != "VmHWM:" or unit != "kB":
        raise ValueError("Expected Linux VmHWM in KiB.")
    return {"wall_ms": wall_ms, "peak_kib": int(value)}


def benchmark():
    if not Path("/proc/self/status").exists():
        raise RuntimeError("This benchmark uses Linux process memory accounting.")
    size = 50_000
    ids = [f"child-{i:06d}" for i in range(2 * size)]
    results = []
    with TemporaryDirectory() as folder:
        before, after = Path(folder) / "before.ndjson", Path(folder) / "after.ndjson"
        fixture(before, ids[:size])
        for changed in (0, size // 2, size):
            shared = size - changed
            added, removed = ids[size:size + changed], ids[shared:size]
            fixture(after, ids[:shared] + added)
            expected = {"tenant": "demo", "case": "case-001", "added_count": changed,
                        "removed_count": changed, "unchanged_count": shared,
                        "added": added, "removed": removed}
            samples = {"stdout": [], "atomic": []}
            for repetition in range(3):
                modes = ("atomic", "stdout") if repetition % 2 else ("stdout", "atomic")
                for mode in modes:
                    target = Path(folder) / f"{mode}.json"
                    samples[mode].append(trial(mode, before, after, target, expected))
            for mode, runs in samples.items():
                results.append({"rows_per_file": size, "changed_per_side": changed, "mode": mode,
                                "samples": runs, "median_peak_kib": median(r["peak_kib"] for r in runs),
                                "median_wall_ms": median(r["wall_ms"] for r in runs)})
    return results


if __name__ == "__main__":
    print(json.dumps(benchmark(), indent=2))
