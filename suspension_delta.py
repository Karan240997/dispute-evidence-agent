"""Compare the suspended notification IDs in two completed local snapshots."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile, TemporaryFile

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


def walk_delta(before, after, tenant, case, add, remove):
    """Deliver ordered changes to private sinks and validate both inputs through EOF."""
    unchanged = 0
    with before.open(encoding="utf-8", newline="") as old, after.open(encoding="utf-8", newline="") as new:
        left, right = child_ids(old, tenant, case), child_ids(new, tenant, case)
        a, b = next(left, None), next(right, None)
        while a is not None or b is not None:
            if b is None or (a is not None and a < b):
                remove(a)
                a = next(left, None)
            elif a is None or b < a:
                add(b)
                b = next(right, None)
            else:
                unchanged += 1
                a, b = next(left, None), next(right, None)
    return unchanged


def compare(before, after, tenant, case):
    added, removed = [], []
    unchanged = walk_delta(before, after, tenant, case, added.append, removed.append)
    return {"tenant": tenant, "case": case, "added_count": len(added),
            "removed_count": len(removed), "unchanged_count": unchanged,
            "added": added, "removed": removed}


class ArrayItems:
    """Write comma-separated JSON strings without retaining earlier values."""

    def __init__(self, stream):
        self.stream = stream
        self.count = 0

    def append(self, child):
        if self.count:
            self.stream.write(",")
        self.stream.write(json.dumps(child))
        self.count += 1


def publish_delta(before, after, tenant, case, destination):
    """Publish one complete JSON object on a successful same-directory rename."""
    if destination.exists() and any(destination.samefile(path) for path in (before, after)):
        raise ValueError("The report destination must differ from both input files.")
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent,
                                prefix=".delta-", delete=False) as report:
            temporary = Path(report.name)
            with TemporaryFile(mode="w+", encoding="utf-8", dir=destination.parent) as spool:
                report.write('{"tenant":' + json.dumps(tenant) + ',"case":' + json.dumps(case) + ',"added":[')
                added, removed = ArrayItems(report), ArrayItems(spool)
                unchanged = walk_delta(before, after, tenant, case, added.append, removed.append)
                report.write('],"removed":[')
                spool.seek(0)
                copyfileobj(spool, report, length=64 * 1024)
                report.write('],"added_count":%d,"removed_count":%d,"unchanged_count":%d}\n'
                             % (added.count, removed.count, unchanged))
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--output", type=Path, help="Atomically publish a bounded-memory JSON report.")
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    tenant, cases = configured_scope()
    if not tenant or args.case not in cases:
        parser.error("Set REVIEW_TENANT and select a case assigned in REVIEW_CASES.")
    try:
        if args.output is None:
            print(json.dumps(compare(args.before, args.after, tenant, args.case)))
        else:
            publish_delta(args.before, args.after, tenant, args.case, args.output)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Comparison failed: {error}\n")
