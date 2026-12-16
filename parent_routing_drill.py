"""Compare fixed benchmark parent routes using the normal v3 publication and retirement functions."""
import argparse
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from parent_contention_drill import run_workload, SCOPE, TOTAL
from suspension_stages import scope_digest

SCOPES = 16
WORKERS = 8


def routed_report(root, scope_id, parent_count):
    name = f"report-{scope_id}"
    bucket = int(scope_digest(Path(name), *SCOPE), 16) % parent_count
    return root / f"parent-{bucket}" / name


def routing_cell(parent_count, hot, retirement):
    with TemporaryDirectory() as folder:
        root = Path(folder)
        parents = [root / f"parent-{i}" for i in range(parent_count)]
        for parent in parents:
            parent.mkdir()
        if hot:
            ids = [0 if i % 4 != 3 else 1 + (i // 4) % (SCOPES - 1) for i in range(TOTAL)]
        else:
            ids = [i % SCOPES for i in range(TOTAL)]
        reports = [routed_report(root, i, parent_count) for i in ids]
        result = run_workload(root, WORKERS, reports, retirement)
        counts = [result["parent_acquisitions"].get(p.name, 0) for p in parents]
        if len(set(ids)) != SCOPES or max(Counter(ids).values()) != (72 if hot else 6):
            raise AssertionError("Unexpected assignment concentration.")
        # No extra destination may appear in a different bucket for the same scope.
        if set(root.glob("parent-*/report-*")) != set(reports):
            raise AssertionError("Installed report locations differ from frozen routes.")
        return dict(parents=parent_count, traffic="hot" if hot else "even",
                    busiest_parent_publications=max(counts), **result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true", help="Replay one hot pair with retirement.")
    args = parser.parse_args()
    results = []
    for trial in range(1 if args.smoke else 3):
        for hot in ((True,) if args.smoke else (False, True)):
            for retire in ((True,) if args.smoke else (False, True)):
                for parents in ((4, 1) if trial % 2 else (1, 4)):
                    results.append({"trial": trial + 1, **routing_cell(parents, hot, retire)})
    print(json.dumps(results, indent=2))
