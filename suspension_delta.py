"""Compare the suspended notification IDs in two completed local snapshots."""
import argparse
from datetime import datetime
import json
from pathlib import Path

from desk_assignment import configured_scope


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON field.")
    return fields


def records(stream):
    for line in stream:
        if not line.endswith("\n"):
            raise ValueError("Unterminated NDJSON record.")
        record = json.loads(line, object_pairs_hook=unique_fields)
        if not isinstance(record, dict):
            raise ValueError("Expected a JSON object.")
        yield record


def child_ids(stream, tenant, case):
    items = records(stream)
    header = next(items, {})
    if (header.get("type") != "snapshot" or type(header.get("version")) is not int
            or header["version"] != 1):
        raise ValueError("Missing or unsupported snapshot header.")
    if header.get("tenant") != tenant or header.get("case") != case:
        raise PermissionError("Snapshot is outside the selected assignment.")
    if not isinstance(header.get("snapshot"), str) or not header["snapshot"]:
        raise ValueError("Missing database snapshot identifier.")
    stamp = header.get("started_at")
    if not isinstance(stamp, str) or datetime.fromisoformat(stamp).tzinfo is None:
        raise ValueError("Expected a timestamp with a time zone.")
    previous = ""
    count = 0
    for row in items:
        if row.get("type") == "complete":
            if type(row.get("count")) is not int or row["count"] != count:
                raise ValueError("Completion count differs from the number of rows.")
            if next(items, None) is not None:
                raise ValueError("Unexpected records after completion.")
            return
        child = row.get("child_id")
        if row.get("type") != "suspension" or not isinstance(child, str) or child <= previous or "\x00" in child:
            raise ValueError("Expected strictly increasing suspension IDs.")
        child.encode("utf-8")  # Reject unpaired surrogates, which PostgreSQL cannot emit.
        previous = child
        count += 1
        yield child
    raise ValueError("Missing completion record.")


def compare(before, after, tenant, case):
    """Merge two validated, bytewise sorted inputs, retaining only changed IDs."""
    added, removed = [], []
    unchanged = 0
    with before.open(encoding="utf-8", newline="") as old, after.open(encoding="utf-8", newline="") as new:
        left, right = child_ids(old, tenant, case), child_ids(new, tenant, case)
        a, b = next(left, None), next(right, None)
        while a is not None or b is not None:
            if b is None or (a is not None and a < b):
                removed.append(a)
                a = next(left, None)
            elif a is None or b < a:
                added.append(b)
                b = next(right, None)
            else:
                unchanged += 1
                a, b = next(left, None), next(right, None)
    return {"tenant": tenant, "case": case, "added_count": len(added),
            "removed_count": len(removed), "unchanged_count": unchanged,
            "added": added, "removed": removed}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    tenant, cases = configured_scope()
    if not tenant or args.case not in cases:
        parser.error("Set REVIEW_TENANT and select a case assigned in REVIEW_CASES.")
    try:
        report = compare(args.before, args.after, tenant, args.case)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Comparison failed: {error}\n")
    print(json.dumps(report))
