"""Restore approved synthetic report bytes and verify them offline."""
import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
import os
from pathlib import Path
import re
import sqlite3
from tempfile import NamedTemporaryFile

from late_review import ReportPair
from route_migration import ReportRoute
from suspension_stages import directory_lock, fcntl, leased_stage, recover_entry, scoped_directory, stage_prefix

RESTORE_SCOPE = "offline-archive-restore"


@contextmanager
def restore_stage(destination, route):
    if fcntl is None:
        with NamedTemporaryFile(dir=destination.parent) as stage:
            yield stage.name, stage
        return
    with leased_stage(destination, RESTORE_SCOPE, route.digest, "scoped") as (path, stream):
        yield path, stream.buffer


def recover_restore(route, destination):
    """Remove only unlocked restore stages for this destination and assignment."""
    if fcntl is None:
        raise ValueError("Restore recovery requires POSIX flock.")
    if destination.resolve().is_relative_to(route.root.resolve()):
        raise ValueError("Select an offline destination outside the review root.")
    result = {"active": 0, "reclaimed": 0, "logical_bytes": 0}
    with directory_lock(destination.parent):
        folder = scoped_directory(destination, RESTORE_SCOPE, route.digest)
        if folder is None:
            return result
        identity = folder.stat()
        entries = os.scandir(folder)
    prefix = stage_prefix(destination, RESTORE_SCOPE, route.digest)
    with entries:
        for entry in entries:
            if entry.name.startswith(prefix) and re.fullmatch("[0-9a-f]{32}", entry.name[len(prefix):]):
                recover_entry(Path(entry.path), result, destination.parent, identity, published_path=destination)
    return result


def verify_digest(content, late_digest):
    if sha256(content).hexdigest() != late_digest:
        raise ValueError("Late report checksum differs from the reviewed digest.")


def verify(content, route, late_digest):
    verify_digest(content, late_digest)
    route.parse(content)


def restore(route, pair, destination):
    database = (route.root / ".late-reviews.sqlite3").resolve()
    if destination.resolve().is_relative_to(route.root.resolve()):
        raise ValueError("Select an offline destination outside the review root.")
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("""SELECT archived FROM reviews
                            WHERE scope=? AND late=? AND active=?
                            AND decision='archive-copy' AND archived IS NOT NULL""",
                         (route.digest, pair.late, pair.active)).fetchone()
    if row is None:
        raise ValueError("No approved archive for this assignment and report pair.")
    content, = row
    verify(content, route, pair.late)
    with restore_stage(destination, route) as (stage_path, stage):
        stage.write(content)
        stage.flush()
        try:
            os.link(stage_path, destination)
        except FileExistsError:
            if destination.is_symlink() or not destination.is_file():
                raise ValueError("Expected a regular offline evidence file.")
            verify(destination.read_bytes(), route, pair.late)
            return "already-restored"
    return "restored"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("restore", "verify", "recover"))
    parser.add_argument("file", type=Path)
    for field in ("tenant", "case", "name"):
        parser.add_argument("--" + field, required=True)
    parser.add_argument("--late")
    parser.add_argument("--root", type=Path)
    parser.add_argument("--active")
    args = parser.parse_args()
    if args.action != "recover" and not args.late:
        parser.error("restore and verify require --late")
    if args.action == "recover" and not args.root:
        parser.error("recover requires --root")
    if args.action == "restore" and (not args.root or not args.active):
        parser.error("restore requires --root and --active")
    route = ReportRoute(args.root or Path("."), args.tenant, args.case, args.name)
    if args.action == "recover":
        import json
        print(json.dumps(recover_restore(route, args.file)))
    elif args.action == "verify":
        verify(args.file.read_bytes(), route, args.late)
        print("verified")
    else:
        print(restore(route, ReportPair(args.late, args.active), args.file))


if __name__ == "__main__":
    main()
