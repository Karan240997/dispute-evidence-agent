"""Exercise analyst acknowledgment races against local synthetic report pairs."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter

from late_review import acknowledge, archive_copy, preview
from route_migration import ReportRoute


def fixture(root, case, count):
    route = ReportRoute(root, "demo", case, "report")
    for version in ("v1", "v2"):
        path = route.path(version)
        path.parent.mkdir(parents=True, exist_ok=True)
        ids = [f"{version}-{i:06d}" for i in range(count)]
        path.write_text(json.dumps(dict(tenant="demo", case=case, added=ids, added_count=count,
                                       removed=[], removed_count=0, unchanged_count=0)))
    route.activate()
    return route


def trial(count):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        route = fixture(root, "case-1", count)
        pair = preview(route)
        start = perf_counter()
        with ThreadPoolExecutor(max_workers=8) as pool:
            acks = list(pool.map(lambda _: acknowledge(route, pair, "analyst-A", "archive-copy"), range(8)))
            archives = list(pool.map(lambda _: archive_copy(route, pair, "analyst-A"), range(8)))
        elapsed = round((perf_counter() - start) * 1000, 3)
        with sqlite3.connect(root / ".late-reviews.sqlite3") as db:
            rows = db.execute("SELECT archived FROM reviews").fetchall()
        assert rows == [(route.path("v1").read_bytes(),)]
        assert acks.count("acknowledged") == archives.count("archived") == 1
        assert acks.count("already-acknowledged") == archives.count("already-archived") == 7
        assert preview(route) == pair
        return dict(ids_per_version=count, archived_bytes=len(rows[0][0]), acknowledgments=1,
                    acknowledgment_replays=7, copies=1, copy_replays=7, elapsed_ms=elapsed)


if __name__ == "__main__":
    print(json.dumps([trial(n) for n in (16, 4096)], indent=2))
