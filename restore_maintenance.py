"""Retire empty restore directories for a stream of trusted offline assignments."""
import argparse
from itertools import islice
import json
from pathlib import Path
import stat
import sys

from archive_restore import RESTORE_SCOPE, verify
from route_migration import ReportRoute
from suspension_stages import retire_empty


def retire_verified(route, destination, digest):
    if destination.resolve().is_relative_to(route.root.resolve()):
        raise ValueError("Select an offline destination outside the review root.")
    try:
        info = destination.lstat()
    except FileNotFoundError:
        return "missing"
    if not stat.S_ISREG(info.st_mode):
        return "invalid"
    try:
        verify(destination.read_bytes(), route, digest)
    except ValueError:
        return "invalid"
    return retire_empty(destination, RESTORE_SCOPE, route.digest)


def retire_batch(assignments, limit):
    """Advance a caller-owned iterator by at most limit assignments."""
    if type(limit) is not int or limit <= 0:
        raise ValueError("Limit must be a positive integer.")
    counts = dict(examined=0, retired=0, nonempty=0, absent=0, invalid=0, missing=0)
    for route, destination, digest in islice(assignments, limit):
        counts[retire_verified(route, destination, digest)] += 1
        counts["examined"] += 1
    return counts


def assignments(lines):
    for line in lines:
        row = json.loads(line)
        route = ReportRoute(Path(row["root"]), row["tenant"], row["case"], row["name"])
        yield route, Path(row["destination"]), row["late"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=32)
    args = parser.parse_args()
    inventory = assignments(sys.stdin)
    while (page := retire_batch(inventory, args.batch_size))["examined"]:
        print(json.dumps(page), flush=True)
