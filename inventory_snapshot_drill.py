"""Measure first and resumed pages on two sizes of synthetic inventory."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from maintenance_cursor import resume


def trial(size, snapshot_first):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "inventory.jsonl"
        with source.open("w") as stream:
            for i in range(size):
                row = dict(root=str(root / "reviews"), destination=str(root / f"missing-{i}"),
                           case=f"case-{i}", tenant="synthetic", name="draft", late="fixture")
                stream.write(json.dumps(row) + "\n")
        pin = sha256(source.read_bytes()).hexdigest()
        results = {}
        receipts = []
        for snapshot in (snapshot_first, not snapshot_first):
            mode = "snapshot" if snapshot else "full"
            state = root / (mode + ".sqlite")
            times = []
            pages = []
            for page in range(9):
                start = perf_counter_ns()
                receipt = resume(source, pin, state, 16, snapshot=snapshot)
                times.append(round((perf_counter_ns() - start) / 1_000_000, 3))
                assert receipt["examined"] == (page + 1) * 16
                assert receipt["batch"]["missing"] == 16
                pages.append(receipt)
            receipts.append(pages)
            results[mode] = dict(first_ms=times[0], resumed_ms=times[1:],
                                 state_bytes=state.stat().st_size)
        assert receipts[0] == receipts[1]
        return dict(assignments=size, bytes=source.stat().st_size, pin=pin,
                    first_mode="snapshot" if snapshot_first else "full",
                    matching_pages=len(receipts[0]), results=results)


if __name__ == "__main__":
    print(json.dumps([trial(1024, False), trial(16384, True)], indent=2))
