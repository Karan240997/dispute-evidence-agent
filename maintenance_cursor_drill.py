"""Kill and restart a local maintenance worker on both sides of a batch commit."""
from hashlib import sha256
import json
from multiprocessing import get_context
import os
from pathlib import Path
import signal
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from archive_restore import restore, verify
from late_review import acknowledge, archive_copy, preview
from late_review_drill import fixture
from maintenance_cursor import resume
from restore_maintenance import retire_batch


def prepare(root, size, *, changed_ids=8):
    return prepare_counts(root, (changed_ids for _ in range(size)))


def prepare_counts(root, counts):
    """Restore one synthetic case for each requested changed-ID count."""
    rows = []
    reports = []
    for i, changed_ids in enumerate(counts):
        route = fixture(root / "reviews" / f"case-{i}", f"case-{i}", changed_ids)
        pair = preview(route)
        acknowledge(route, pair, "analyst", "archive-copy")
        archive_copy(route, pair, "analyst")
        dest = root / f"offline-{i}.json"
        restore(route, pair, dest)
        rows.append(dict(root=str(route.root), destination=str(dest), tenant=route.tenant,
                         case=route.case, name=route.name, late=pair.late))
        reports.append((dest, route, pair.late))
    path = root / "assignments.jsonl"
    path.write_bytes(b"".join((json.dumps(row)+"\n").encode() for row in rows))
    return path, sha256(path.read_bytes()).hexdigest(), reports


def crash(path, pin, state, phase):
    def finish_batch(*args):
        counts = retire_batch(*args)
        if phase == "before":
            os.kill(os.getpid(), signal.SIGKILL)
        return counts
    with patch("maintenance_cursor.retire_batch", finish_batch):
        resume(path, pin, state, 4)
    os.kill(os.getpid(), signal.SIGKILL)


def trial(size, phase):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        path, pin, reports = prepare(root, size)
        state = root / "cursor.db"
        worker = get_context("spawn").Process(target=crash, args=(path,pin,state,phase))
        worker.start()
        worker.join(30)
        if worker.exitcode != -signal.SIGKILL:
            if worker.is_alive():
                worker.kill()
                worker.join()
            raise AssertionError("Worker failed to reach the injection point")
        started = perf_counter()
        repeated = 0
        resumed = 0
        while True:
            page = resume(path, pin, state, 4)
            repeated += page["batch"]["absent"]
            resumed += page["batch"]["examined"]
            if page["complete"]:
                break
        elapsed = (perf_counter()-started)*1000
        assert page["examined"] == size
        assert repeated == (4 if phase == "before" else 0)
        assert resumed == (size if phase == "before" else size-4)
        for dest, route, digest in reports:
            verify(dest.read_bytes(), route, digest)
        return dict(assignments=size, kill=phase, resumed=resumed, repeated=repeated,
                    verified_outputs=size, restart_ms=round(elapsed,3))


if __name__ == "__main__":
    print(json.dumps([trial(n,phase) for n in (8,64) for phase in ("before","after")], indent=2))
