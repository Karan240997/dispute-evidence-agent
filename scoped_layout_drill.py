"""Replay shared and per-scope recovery against the same synthetic directory."""
from contextlib import ExitStack
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from suspension_stages import leased_stage, recovery_batches, stage_prefix


def drill():
    with TemporaryDirectory() as folder:
        root = Path(folder)
        report = root / "report"
        protected = [root / f"unrelated-{i}" for i in range(12_000)]
        for path in protected:
            path.write_bytes(b"keep")
        scope = (report, "demo", "case-001")
        prefix = stage_prefix(*scope)
        results = []
        with ExitStack() as stack:
            active = {layout: stack.enter_context(leased_stage(*scope, layout))[0]
                      for layout in ("shared", "scoped")}
            for trial in range(3):
                for stage in active.values():
                    for i in range(9):
                        (stage.parent / (prefix + f"{i:032x}")).write_bytes(b"abandoned")
                for layout in (("scoped", "shared") if trial % 2 else ("shared", "scoped")):
                    start = perf_counter_ns()
                    batches = list(recovery_batches(*scope, 64, layout))
                    elapsed = (perf_counter_ns() - start) / 1e6
                    counts = {key: sum(batch[key] for batch in batches)
                              for key in ("examined", "reclaimed", "active", "logical_bytes")}
                    expected_entries = 10 if layout == "scoped" else 12_011
                    if counts != {"examined": expected_entries, "reclaimed": 9, "active": 1, "logical_bytes": 81}:
                        raise AssertionError(counts)
                    if not all(stage.is_file() for stage in active.values()):
                        raise AssertionError("Live stage was lost.")
                    results.append(dict(trial=trial + 1, layout=layout, **counts,
                                        batches=len(batches), elapsed_ms=round(elapsed, 3)))
            if any(path.read_bytes() != b"keep" for path in protected):
                raise AssertionError("Unrelated file changed.")
        return results


if __name__ == "__main__":
    print(json.dumps(drill(), indent=2))
