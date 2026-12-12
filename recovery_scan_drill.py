"""Compare warm publisher startup with and without an active directory traversal."""
import json
import multiprocessing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from contextlib import contextmanager
from unittest.mock import patch

from suspension_delta import compare, publish_delta
from suspension_delta_benchmark import fixture
from suspension_stages import leased_stage, recover, recovery_batches, stage_prefix


def publisher(before, after, report, channel):
    @contextmanager
    def observed(*args):
        with leased_stage(*args) as stage:
            acquired.append(perf_counter_ns())
            yield stage

    with channel, patch("suspension_delta.leased_stage", observed):
        channel.send("ready")
        for _ in range(2):
            channel.recv()
            acquired = []
            start = perf_counter_ns()
            publish_delta(before, after, "demo", "case-001", report)
            channel.send((start, acquired[0]))


def receive(channel):
    if not channel.poll(15):
        raise RuntimeError("Publisher timed out.")
    return channel.recv()


def trial(root, protected):
    before, after, report = [root / n for n in ("before", "after", "report")]
    fixture(before, ["b"])
    fixture(after, ["a", "c"])
    expected = compare(before, after, "demo", "case-001")
    prefix = stage_prefix(report, "demo", "case-001")
    orphans = [root / (prefix + f"{i:032x}") for i in range(9)]
    for path in orphans:
        path.write_bytes(b"abandoned")
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    process = ctx.Process(target=publisher, args=(before, after, report, child))
    process.start()
    child.close()
    try:
        assert receive(parent) == "ready"
        parent.send("idle")
        idle_start, idle_lock = receive(parent)
        assert json.loads(report.read_bytes()) == expected
        report.unlink()
        total = 0
        examined = 0
        reclaimed_bytes = 0
        largest = 0
        count = 0
        scan_start = perf_counter_ns()
        for batch in recovery_batches(report, "demo", "case-001", 64):
            count += 1
            if count == 1:
                parent.send("scan active")
            total += batch["reclaimed"]
            reclaimed_bytes += batch["logical_bytes"]
            largest = max(largest, batch["examined"])
            examined += batch["examined"]
        scan_end = perf_counter_ns()
        concurrent_start, concurrent_lock = receive(parent)
        process.join(15)
        assert process.exitcode == 0 and json.loads(report.read_bytes()) == expected
        assert largest == 64 and total == 9 and reclaimed_bytes == 81
        assert examined >= len(protected) + len(orphans) + 2
        assert all(not path.exists() for path in orphans)
        assert all(path.read_bytes() == b"keep" for path in protected)
        assert recover(report, "demo", "case-001", 64)["reclaimed"] == 0
        return {"examined": examined, "batches": count, "max_entries": largest,
                "reclaimed": total, "reclaimed_bytes": reclaimed_bytes,
                "idle_startup_ms": round((idle_lock-idle_start)/1e6, 3),
                "concurrent_startup_ms": round((concurrent_lock-concurrent_start)/1e6, 3),
                "acquired_during_pass": scan_start <= concurrent_start <= concurrent_lock <= scan_end,
                "pass_ms": round((scan_end-scan_start)/1e6, 3)}
    finally:
        if process.is_alive():
            process.kill()
        process.join()
        parent.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions to run the benchmark.")
    with TemporaryDirectory() as folder:
        root = Path(folder)
        protected = [root / f"unrelated-{i}" for i in range(12_000)]
        for path in protected:
            path.write_bytes(b"keep")
        print(json.dumps([trial(root, protected) for _ in range(3)], indent=2))
