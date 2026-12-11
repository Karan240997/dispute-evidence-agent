"""Time five offline CLI runs and verify every changed ID against the frozen workload."""
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT = Path(__file__).resolve().parent


def fixture(path, ids):
    header = {"type": "snapshot", "version": 1, "tenant": "demo", "case": "case-001",
              "started_at": "2026-01-01T00:00:00+00:00", "snapshot": "1:2:"}
    with path.open("w", encoding="utf-8") as out:
        print(json.dumps(header), file=out)
        for child in ids:
            print(json.dumps({"type": "suspension", "child_id": child}), file=out)
        print(json.dumps({"type": "complete", "count": len(ids)}), file=out)


def benchmark():
    ids = [f"child-{i:05d}" for i in range(25_000)]
    with TemporaryDirectory() as folder:
        before, after = Path(folder) / "before.ndjson", Path(folder) / "after.ndjson"
        fixture(before, ids[:20_000])
        fixture(after, ids[:15_000] + ids[20_000:])
        samples = []
        for _ in range(5):
            start = perf_counter()
            output = subprocess.check_output(
                [sys.executable, str(ROOT / "suspension_delta.py"), "--case", "case-001", before, after],
                env={**os.environ, "REVIEW_TENANT": "demo", "REVIEW_CASES": "case-001"})
            samples.append(round(1000 * (perf_counter() - start), 3))
            expected = {"tenant": "demo", "case": "case-001", "added_count": 5000,
                        "removed_count": 5000, "unchanged_count": 15000, "added": ids[20000:],
                        "removed": ids[15000:20000]}
            if json.loads(output) != expected:
                raise AssertionError("CLI report differs from the frozen ID sets.")
        return {"before": 20_000, "after": 20_000, "added": 5000, "removed": 5000,
                "unchanged": 15000, "input_bytes": before.stat().st_size + after.stat().st_size,
                "output_bytes": len(output), "wall_ms": samples, "median_ms": statistics.median(samples)}


if __name__ == "__main__":
    print(json.dumps(benchmark(), indent=2))
