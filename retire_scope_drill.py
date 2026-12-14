"""Measure idle directory retention and retirement with eight active leases."""
from contextlib import ExitStack
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from suspension_stages import leased_stage, retire_empty, scoped_directory


def trial():
    with TemporaryDirectory() as folder, ExitStack() as live:
        root = Path(folder)
        scopes = [(root / "report", "demo", f"case-{i}") for i in range(256)]
        held = []
        for i, scope in enumerate(scopes):
            lease = leased_stage(*scope, "scoped")
            if i < 8:
                path, stream = live.enter_context(lease)
                stream.write("keep")
                stream.flush()
                held.append((path, path.stat().st_ino))
            else:
                with lease:
                    pass
        directories = [scoped_directory(*scope) for scope in scopes]
        blocks = sum(path.stat().st_blocks for path in directories)
        start = perf_counter_ns()
        statuses = [retire_empty(*scope) for scope in scopes]
        elapsed = round((perf_counter_ns() - start) / 1e6, 3)
        if statuses != ["nonempty"] * 8 + ["retired"] * 248:
            raise AssertionError("Unexpected first-pass statuses")
        if any(path.stat().st_ino != ino or path.read_text() != "keep" for path, ino in held):
            raise AssertionError("Live stage changed.")
        live.close()
        if [retire_empty(*scope) for scope in scopes[:8]] != ["retired"] * 8:
            raise AssertionError("Newly idle directories were not retired.")
        if any(retire_empty(*s) != "absent" for s in scopes) or list(root.iterdir()):
            raise AssertionError("Repeated retirement was not idempotent.")
        return {"assignments": 256, "directory_stat_blocks_512B": blocks, "retired_first": 248,
                "active_preserved": 8, "retired_after_close": 8, "remaining": 0, "first_pass_ms": elapsed}


if __name__ == "__main__":
    print(json.dumps([trial() for _ in range(3)], indent=2))
