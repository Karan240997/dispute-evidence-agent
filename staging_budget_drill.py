"""Measure logical staging bytes and replay exact-cap and one-byte-short publications."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from suspension_delta import publish_delta
from suspension_delta_benchmark import fixture


def drill():
    size = 50_000
    ids = [f"child-{i:06d}" for i in range(2 * size)]
    results = []
    with TemporaryDirectory() as folder:
        before, after, report = [Path(folder) / name for name in ("before", "after", "report")]
        fixture(before, ids[:size])
        for changed in (0, size // 2, size):
            shared = size - changed
            added, removed = ids[size:size + changed], ids[shared:size]
            fixture(after, ids[:shared] + added)
            expected = {"tenant": "demo", "case": "case-001", "added_count": changed,
                        "removed_count": changed, "unchanged_count": shared, "added": added,
                        "removed": removed}
            measured = publish_delta(before, after, "demo", "case-001", report)
            complete = report.read_bytes()
            if json.loads(complete) != expected or len(complete) != measured["staged_report_bytes"]:
                raise AssertionError("Unrestricted output differs from the expected report.")
            cap = measured["peak_staging_bytes"]
            with report.open("rb") as original:
                try:
                    publish_delta(before, after, "demo", "case-001", report, cap - 1)
                except ValueError as error:
                    if "Combined staging byte limit exceeded" not in str(error):
                        raise
                else:
                    raise AssertionError("One-byte-short publication succeeded.")
                if not os.path.samestat(report.stat(), os.fstat(original.fileno())) or report.read_bytes() != complete:
                    raise AssertionError("Rejected publication replaced the old report.")
            retry = publish_delta(before, after, "demo", "case-001", report, cap)
            if retry != measured or report.read_bytes() != complete:
                raise AssertionError("Exact-budget retry differs from the unrestricted result.")
            if set(Path(folder).iterdir()) != {report, before, after}:
                raise AssertionError("Unexpected staging residue.")
            results.append({"ids_per_input": size, "changed_per_side": changed, **measured,
                            "short_budget_preserved": True, "exact_budget_reproduced": True})
    return results


if __name__ == "__main__":
    print(json.dumps(drill(), indent=2))
