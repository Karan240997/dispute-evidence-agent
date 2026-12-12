"""Kill one of two real publishers and recover its stage before allowing the other to finish."""
import argparse
import json
import multiprocessing
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

from suspension_delta import compare, publish_delta, StagedWriter
from suspension_delta_benchmark import fixture
from suspension_stages import recover, stage_prefix


def worker(before, after, report, channel):
    write = StagedWriter.write

    def pause(self, text):
        result = write(self, text)
        if text == '"new-00063"':
            self.stream.flush()
            channel.send(os.fstat(self.stream.fileno()).st_ino)
            channel.recv()
        return result

    with channel, patch.object(StagedWriter, "write", pause):
        publish_delta(before, after, "demo", "case-001", report)


def trial():
    ctx = multiprocessing.get_context("spawn")
    with TemporaryDirectory() as folder:
        root = Path(folder)
        before, after, report = [root / name for name in ("before", "after", "report")]
        fixture(before, [f"old-{i:05d}" for i in range(200)])
        fixture(after, [f"new-{i:05d}" for i in range(200)])
        publish_delta(before, before, "demo", "case-001", report)
        previous = (report.stat().st_ino, report.read_bytes())
        protected = [root / ".delta-legacy", root / (stage_prefix(report, "peer", "case-001") + "0"*32),
                     root / (stage_prefix(report, "demo", "case-002") + "0"*32),
                     root / (stage_prefix(root / "other-report", "demo", "case-001") + "0"*32)]
        for path in protected:
            path.write_bytes(b"outside selection")
        jobs = []
        channels = []
        try:
            snapshots = []
            for _ in range(2):
                parent, child = ctx.Pipe()
                proc = ctx.Process(target=worker, args=(before, after, report, child))
                proc.start()
                child.close()
                jobs.append(proc)
                channels.append(parent)
                if not parent.poll(15):
                    raise RuntimeError("Writer did not reach its checkpoint.")
                inode = parent.recv()
                path, = [p for p in root.iterdir() if p.stat().st_ino == inode]
                snapshots.append((path, inode, path.read_bytes()))
            jobs[0].kill()
            jobs[0].join(10)
            if jobs[0].exitcode != -9:
                raise AssertionError("Writer did not exit on SIGKILL.")
            start = perf_counter_ns()
            outcome = recover(report, "demo", "case-001")
            elapsed = (perf_counter_ns() - start) / 1e6
            dead, live = snapshots
            assert outcome == {"reclaimed": 1, "active": 1, "logical_bytes": len(dead[2])}
            assert not dead[0].exists() and jobs[1].is_alive()
            assert (live[0].stat().st_ino, live[0].read_bytes()) == live[1:]
            assert (report.stat().st_ino, report.read_bytes()) == previous
            assert recover(report, "demo", "case-001") == {"reclaimed": 0, "active": 1, "logical_bytes": 0}
            channels[1].send("finish")
            jobs[1].join(15)
            assert jobs[1].exitcode == 0 and json.loads(report.read_text()) == compare(before, after, "demo", "case-001")
            assert recover(report, "demo", "case-001") == {"reclaimed": 0, "active": 0, "logical_bytes": 0}
            assert all(p.read_bytes() == b"outside selection" for p in protected)
            return outcome, round(elapsed, 3)
        finally:
            for proc in jobs:
                if proc.is_alive():
                    proc.kill()
                proc.join(10)
            for channel in channels:
                channel.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions to verify this drill.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timing", action="store_true")
    args = parser.parse_args()
    trials = []
    for _ in range(3):
        result, ms = trial()
        if args.timing:
            result["sweep_ms"] = ms
        trials.append(result)
    print(json.dumps(trials, indent=2))
