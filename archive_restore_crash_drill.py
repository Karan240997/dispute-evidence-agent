"""Terminate an offline restorer while its publication link is pending or installed."""
import json
import multiprocessing as mp
import os
from pathlib import Path
import signal
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from archive_restore import recover_restore, restore, verify
from late_review import acknowledge, archive_copy, preview
from late_review_drill import fixture


def paused_restore(route, pair, output, phase, signal_ready, resume):
    link = os.link

    def pause(src, dst):
        if phase == "after":
            link(src, dst)
        signal_ready.set()
        if not resume.wait(30):
            raise TimeoutError("publisher pause expired")
        if phase == "before":
            link(src, dst)

    with patch("archive_restore.os.link", pause):
        restore(route, pair, output)


def trial(count, phase):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        route = fixture(root / "reviews", "case-1", count)
        pair = preview(route)
        acknowledge(route, pair, "analyst-A", "archive-copy")
        archive_copy(route, pair, "analyst-A")
        expected = route.path("v1").read_bytes()
        for version in ("v1", "v2"):
            route.path(version).unlink()
        out = root / "offline.json"
        ctx = mp.get_context("spawn")
        ready, resume = ctx.Event(), ctx.Event()
        proc = ctx.Process(target=paused_restore, args=(route, pair, out, phase, ready, resume))
        proc.start()
        try:
            assert ready.wait(20), "writer did not reach publication boundary"
            active = recover_restore(route, out)
            assert active["active"] == 1 and active["reclaimed"] == 0
        finally:
            proc.kill()
            proc.join(10)
        assert proc.exitcode == -signal.SIGKILL
        assert out.exists() == (phase == "after")
        if out.exists():
            assert out.read_bytes() == expected
        start = perf_counter()
        recovered = recover_restore(route, out)
        elapsed = round((perf_counter() - start) * 1000, 3)
        assert recovered == {"active": 0, "reclaimed": 1, "logical_bytes": len(expected)}
        assert recover_restore(route, out)["reclaimed"] == 0
        retry = restore(route, pair, out)
        assert retry == ("restored" if phase == "before" else "already-restored")
        verify(out.read_bytes(), route, pair.late)
        return dict(ids=count, phase=phase, archive_bytes=len(expected), protected=active["active"],
                    reclaimed=recovered["reclaimed"], retry=retry, cleanup_ms=elapsed)


if __name__ == "__main__":
    print(json.dumps([trial(n, phase) for n in (16, 4096) for phase in ("before", "after")], indent=2))
