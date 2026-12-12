"""Manage local suspension-report staging files and recover abandoned ones."""
import argparse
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


def stage_prefix(destination, tenant, case):
    scope = json.dumps([destination.name, tenant, case], ensure_ascii=True).encode()
    return ".delta-v1-" + sha256(scope).hexdigest() + "-"


@contextmanager
def directory_lock(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


@contextmanager
def leased_stage(destination, tenant, case):
    if destination.name.startswith(".delta-v1-"):
        raise ValueError("The report destination is in the reserved stage namespace.")
    with ExitStack() as stack:
        if fcntl is None:
            stream = NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                        dir=destination.parent, prefix=".delta-", delete=False)
            path = Path(stream.name)
            stack.callback(path.unlink, missing_ok=True)
        else:
            path = destination.parent / (stage_prefix(destination, tenant, case) + uuid4().hex)
            # Serialize creation and the first flock with a recovery scan.
            with directory_lock(destination.parent):
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                stack.callback(os.close, fd)
                stack.callback(path.unlink, missing_ok=True)
                fcntl.flock(fd, fcntl.LOCK_EX)
                # Keep the lock through close/rename using the original descriptor.
                stream = os.fdopen(os.dup(fd), "w", encoding="utf-8", newline="\n")
        with stream:
            yield path, stream


def recover(destination, tenant, case):
    if fcntl is None:
        raise ValueError("Stage recovery requires a filesystem supporting POSIX flock.")
    prefix = stage_prefix(destination, tenant, case)
    summary = {"reclaimed": 0, "logical_bytes": 0, "active": 0}
    with directory_lock(destination.parent):
        for path in destination.parent.glob(prefix + "*"):
            if not re.fullmatch("[0-9a-f]{32}", path.name[len(prefix):]):
                continue
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                continue
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except FileNotFoundError:
                continue
            try:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    summary["active"] += 1
                    continue
                current = os.fstat(fd)
                try:
                    linked = path.lstat()
                except FileNotFoundError:
                    continue  # Writer finished its rename or aborted.
                if current.st_nlink == 1 and os.path.samestat(current, linked):
                    path.unlink()
                    summary["reclaimed"] += 1
                    summary["logical_bytes"] += current.st_size
            finally:
                os.close(fd)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    tenant, cases = configured_scope()
    if not tenant or args.case not in cases:
        parser.error("Select an assigned tenant and case.")
    try:
        print(json.dumps(recover(args.output, tenant, args.case)))
    except (ValueError, OSError) as error:
        parser.exit(1, f"Recovery failed: {error}\n")
