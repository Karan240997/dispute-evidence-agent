"""Manage local suspension-report staging files and recover abandoned ones."""
import argparse
import errno
from contextlib import contextmanager, ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile
from uuid import uuid4

from desk_assignment import configured_scope

try:
    import fcntl
except ImportError:
    fcntl = None


def scope_digest(destination, tenant, case):
    scope = json.dumps([destination.name, tenant, case], ensure_ascii=True).encode()
    return sha256(scope).hexdigest()


def stage_prefix(destination, tenant, case):
    return ".delta-v1-" + scope_digest(destination, tenant, case) + "-"


def scoped_directory(destination, tenant, case, create=False, *, legacy=False):
    version = "v2" if legacy else "v3"
    folder = destination.parent / (f".delta-scope-{version}-" + scope_digest(destination, tenant, case))
    if create:
        folder.mkdir(mode=0o700, exist_ok=True)
    try:
        info = folder.lstat()
    except FileNotFoundError:
        if create:
            raise
        return None
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_mode & 0o077 or info.st_dev != destination.parent.stat().st_dev):
        raise ValueError("Expected an operator-owned private stage directory on the destination filesystem.")
    return folder


@contextmanager
def directory_lock(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


@contextmanager
def leased_stage(destination, tenant, case, layout="shared"):
    if layout not in ("shared", "scoped"):
        raise ValueError("Unknown writer stage layout.")
    if layout == "scoped" and fcntl is None:
        raise ValueError("Scoped stage directories require POSIX flock.")
    if destination.name.startswith((".delta-v1-", ".delta-scope-v2-", ".delta-scope-v3-")):
        raise ValueError("The report destination is in the reserved stage namespace.")
    with ExitStack() as stack:
        if fcntl is None:
            stream = NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                        dir=destination.parent, prefix=".delta-", delete=False)
            path = Path(stream.name)
            stack.callback(path.unlink, missing_ok=True)
        else:
            # A v3 directory can disappear while empty. Its parent stays in place.
            with directory_lock(destination.parent):
                folder = (scoped_directory(destination, tenant, case, create=True)
                          if layout == "scoped" else destination.parent)
                path = folder / (stage_prefix(destination, tenant, case) + uuid4().hex)
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                stack.callback(os.close, fd)
                stack.callback(path.unlink, missing_ok=True)
                fcntl.flock(fd, fcntl.LOCK_EX)
                # Keep the lock through close/rename using the original descriptor.
                stream = os.fdopen(os.dup(fd), "w", encoding="utf-8", newline="\n")
        with stream:
            yield path, stream


def recover_entry(path, summary, lock_folder, directory_identity=None, published_path=None):
    # Only a matching candidate competes with a writer acquiring its stage lease.
    with directory_lock(lock_folder):
        try:
            if directory_identity is not None and not os.path.samestat(directory_identity, path.parent.stat()):
                return
            info = path.lstat()
        except FileNotFoundError:
            return
        if not stat.S_ISREG(info.st_mode) or (info.st_nlink != 1 and published_path is None):
            return
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                summary["active"] += 1
                return
            current = os.fstat(fd)
            try:
                linked = path.lstat()
            except FileNotFoundError:
                return
            safe_links = current.st_nlink == 1
            if current.st_nlink == 2 and published_path is not None:
                try:
                    safe_links = os.path.samestat(current, published_path.lstat())
                except FileNotFoundError:
                    pass
            if safe_links and os.path.samestat(current, linked):
                path.unlink()
                summary["reclaimed"] += 1
                summary["logical_bytes"] += current.st_size
        finally:
            os.close(fd)


def recovery_batches(destination, tenant, case, batch_size=64, layout="both"):
    """Yield one pass in bounded groups; close the generator when stopping early."""
    if fcntl is None:
        raise ValueError("Stage recovery requires a filesystem supporting POSIX flock.")
    if type(batch_size) is not int or batch_size <= 0:
        raise ValueError("Batch size must be a positive integer.")
    prefix = stage_prefix(destination, tenant, case)
    if layout not in ("scoped", "shared", "both"):
        raise ValueError("Unknown recovery layout.")
    if layout in ("scoped", "both"):
        folder = scoped_directory(destination, tenant, case)
        if folder is not None:
            # Pin the directory iterator before releasing the retirement lock.
            with directory_lock(destination.parent):
                try:
                    identity = folder.stat()
                    entries = os.scandir(folder)
                except FileNotFoundError:
                    entries = None
            if entries is not None:
                with entries:
                    yield from scan_entries(entries, prefix, batch_size, destination.parent, identity)
        legacy = scoped_directory(destination, tenant, case, legacy=True)
        if legacy is not None:
            with os.scandir(legacy) as entries:
                yield from scan_entries(entries, prefix, batch_size, legacy)
    if layout in ("shared", "both"):
        with os.scandir(destination.parent) as entries:
            yield from scan_entries(entries, prefix, batch_size, destination.parent)


def scan_entries(entries, prefix, batch_size, lock_folder, directory_identity=None):
    while True:
        summary = {"examined": 0, "reclaimed": 0, "logical_bytes": 0, "active": 0}
        for _ in range(batch_size):
            entry = next(entries, None)
            if entry is None:
                break
            summary["examined"] += 1
            if entry.name.startswith(prefix) and re.fullmatch("[0-9a-f]{32}", entry.name[len(prefix):]):
                recover_entry(Path(entry.path), summary, lock_folder, directory_identity)
        if summary["examined"]:
            yield summary
        if summary["examined"] < batch_size:
            return


def recover(destination, tenant, case, batch_size=64, layout="both"):
    total = {"reclaimed": 0, "logical_bytes": 0, "active": 0}
    for batch in recovery_batches(destination, tenant, case, batch_size, layout):
        for key in total:
            total[key] += batch[key]
    return total


def retire_empty(destination, tenant, case):
    """Remove only an empty v3 directory for the selected assignment."""
    if fcntl is None:
        raise ValueError("Scope retirement requires POSIX flock.")
    with directory_lock(destination.parent):
        folder = scoped_directory(destination, tenant, case)
        if folder is None:
            return "absent"
        try:
            folder.rmdir()
        except OSError as error:
            if error.errno not in (errno.ENOTEMPTY, errno.EEXIST):
                raise
            return "nonempty"
        return "retired"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=64, help="Maximum directory entries examined per batch.")
    parser.add_argument("--show-batches", action="store_true", help="Emit one flushed JSON record per batch.")
    parser.add_argument("--layout", choices=("shared", "scoped", "both"), default="both")
    parser.add_argument("--retire-empty", action="store_true", help="Retire the selected empty v3 directory.")
    args = parser.parse_args()
    if args.retire_empty and (args.show_batches or args.layout == "shared"):
        parser.error("--retire-empty operates on the scoped directory only.")
    tenant, cases = configured_scope()
    if not tenant or args.case not in cases:
        parser.error("Select an assigned tenant and case.")
    try:
        if args.retire_empty:
            print(json.dumps({"retirement": retire_empty(args.output, tenant, args.case)}))
        elif args.show_batches:
            for batch in recovery_batches(args.output, tenant, args.case, args.batch_size, args.layout):
                print(json.dumps(batch), flush=True)
        else:
            print(json.dumps(recover(args.output, tenant, args.case, args.batch_size, args.layout)))
    except (ValueError, OSError) as error:
        parser.exit(1, f"Recovery failed: {error}\n")
