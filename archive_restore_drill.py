"""Race eight restorers after both source report files have been removed."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from archive_restore import restore, verify
from late_review import acknowledge, archive_copy, preview
from late_review_drill import fixture


def trial(count):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        route = fixture(root / "reviews", "case-1", count)
        pair = preview(route)
        acknowledge(route, pair, "analyst-A", "archive-copy")
        archive_copy(route, pair, "analyst-A")
        original = route.path("v1").read_bytes()
        for version in ("v1", "v2"):
            route.path(version).unlink()
        destination = root / "evidence.json"
        start = perf_counter()
        with ThreadPoolExecutor(max_workers=8) as pool:
            outcomes = list(pool.map(lambda _: restore(route, pair, destination), range(8)))
        elapsed_ms = round((perf_counter() - start) * 1000, 3)
        assert outcomes.count("restored") == 1 and outcomes.count("already-restored") == 7
        (route.root / ".late-reviews.sqlite3").unlink()
        restored = destination.read_bytes()
        verify(restored, route, pair.late)
        assert restored == original
        return dict(ids=count, bytes=len(restored), sha256=pair.late, restored=1,
                    replays=7, elapsed_ms=elapsed_ms)


if __name__ == "__main__":
    print(json.dumps([trial(16), trial(4096)], indent=2))
