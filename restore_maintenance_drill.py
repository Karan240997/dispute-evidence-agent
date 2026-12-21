"""Exercise bounded retirement over archived synthetic reports on a single host."""
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from archive_restore import RESTORE_SCOPE, restore, restore_stage, verify
from late_review import acknowledge, archive_copy, preview
from late_review_drill import fixture
from restore_maintenance import retire_batch, retire_verified
from suspension_stages import scoped_directory


def trial(size, budget):
    with TemporaryDirectory() as tmp:
        base = Path(tmp)
        entries = []
        for i in range(size):
            route = fixture(base / f"reviews-{i}", f"case-{i}", 16)
            pair = preview(route)
            acknowledge(route, pair, "analyst-A", "archive-copy")
            archive_copy(route, pair, "analyst-A")
            output = base / f"offline-{i}.json"
            assert restore(route, pair, output) == "restored"
            entries.append((route, output, pair.late))
        entries[0][1].unlink()
        entries[1][1].write_bytes(b"changed")
        active, out, _ = entries[-1]
        with restore_stage(out, active):
            start = perf_counter()
            iterator = iter(entries)
            pages = []
            while (page := retire_batch(iterator, budget))["examined"]:
                pages.append(page)
            elapsed = round(1000 * (perf_counter() - start), 3)
        counts = sum((Counter(p) for p in pages), Counter())
        assert counts == dict(examined=size, retired=size-3, missing=1, invalid=1, nonempty=1)
        for idx, (route, output, digest) in enumerate(entries):
            assert bool(scoped_directory(output, RESTORE_SCOPE, route.digest)) == (idx < 2 or idx == size-1)
            if idx >= 2:
                verify(output.read_bytes(), route, digest)
        assert retire_verified(*entries[-1]) == "retired"
        assert restore(active, pair, out) == "already-restored"
        return dict(assignments=size, budget=budget, batch_sizes=[p["examined"] for p in pages],
                    outcomes=dict(counts), maintenance_ms=elapsed)


if __name__ == "__main__":
    print(json.dumps([trial(4, 3), trial(64, 7)], indent=2))
