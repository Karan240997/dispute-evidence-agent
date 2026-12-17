"""Pause a version-one publisher across a route cutover and check both versions."""
import errno
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, perf_counter_ns, sleep

from route_migration import ReportRoute
from suspension_delta import publish_delta
from suspension_delta_benchmark import ROOT, fixture
from suspension_stages import scoped_directory, stage_prefix


def fifo_writer(path, process):
    deadline = monotonic() + 15
    while True:
        try:
            return os.fdopen(os.open(path, os.O_WRONLY | os.O_NONBLOCK), "wb")
        except OSError as error:
            if error.errno != errno.ENXIO or process.poll() is not None or monotonic() >= deadline:
                raise
            sleep(.005)


def trial(name):
    with TemporaryDirectory() as folder:
        root = Path(folder)
        route = ReportRoute(root, "demo", "case-001", name)
        old, new = route.path("v1"), route.path("v2")
        old.parent.mkdir(parents=True)
        new.parent.mkdir(parents=True)
        before, after, fifo = [root / n for n in ("before", "after", "fifo")]
        fixture(before, ["original"])
        fixture(after, ["late"])
        os.mkfifo(fifo)
        publish_delta(before, before, route.tenant, route.case, old, stage_layout="scoped")
        previous = route.lookup()
        env = {**os.environ, "REVIEW_TENANT": route.tenant, "REVIEW_CASES": route.case}
        cmd = [sys.executable, str(ROOT / "suspension_delta.py"), "--case", route.case,
               "--stage-layout", "scoped", "--output", old, fifo, after]
        with subprocess.Popen(cmd, env=env) as writer:
            try:
                with fifo_writer(fifo, writer) as feed:
                    fresh = root / "fresh"
                    fixture(fresh, ["new-version"])
                    publish_delta(before, fresh, route.tenant, route.case, new, stage_layout="scoped")
                    if route.lookup() != previous:
                        raise AssertionError("Prepared v2 report became visible before activation.")
                    for dest in (old, new):
                        directory = scoped_directory(dest, route.tenant, route.case)
                        orphan = directory / (stage_prefix(dest, route.tenant, route.case) + "a"*32)
                        orphan.write_bytes(b"dead")
                    recovered = [route.recover(v) for v in ("v1", "v2")]
                    if recovered != [{"active": n, "reclaimed": 1, "logical_bytes": 4} for n in (1, 0)]:
                        raise AssertionError(recovered)
                    start = perf_counter_ns()
                    status = route.activate()
                    elapsed = round((perf_counter_ns() - start)/1e6, 3)
                    active = route.lookup()
                    if status != "activated" or active["added"] != ["new-version"] or route.activate() != "already-active":
                        raise AssertionError("Version selector failed.")
                    if route.retire("v1") != "nonempty" or route.retire("v2") != "retired":
                        raise AssertionError("Retirement affected a live stage or missed the idle directory.")
                    feed.write(before.read_bytes())
                if writer.wait(timeout=15) != 0:
                    raise AssertionError("Earlier writer failed.")
            finally:
                if writer.poll() is None:
                    writer.kill()
        if route.lookup("v1")["added"] != ["late"] or route.lookup() != active:
            raise AssertionError("Late completion was lost or became the canonical version.")
        if route.retire("v1") != "retired" or route.lookup("v2") != active:
            raise AssertionError("Final retirement affected the installed report.")
        return {"report": name, "v2_bucket": new.parent.name, "activation_ms": elapsed,
                "verified_late_completion": True, "selected": route.selected(), "reclaimed_per_version": [1, 1]}


if __name__ == "__main__":
    print(json.dumps([trial(name) for _ in range(3) for name in ("report-3", "report-0")], indent=2))
