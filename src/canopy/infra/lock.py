"""Exclusive `flock` locks: the tick lock on `<state_dir>/lock`, the dispatch lock, and each detached run's lifelock.

A lock is released when the holding process exits, however it exits, so a crashed tick never leaves it held, and a
detached run is alive exactly while its lifelock is held (`procs.running`).
"""

from __future__ import annotations

import fcntl
import os
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Final

LOCK_FILE_NAME: Final = "lock"
#: How long a lock taken without waiting is tried again before it counts as held. `held` takes the lock to test it
#: and lets it go at once, so a process that tries the lock in that instant, as `canopy loop` does while
#: `canopy daemon start` waits on it, would read the test as another holder.
PROBE_GRACE_SECONDS: Final = 0.25
#: The pause between those tries.
PROBE_RETRY_SECONDS: Final = 0.005


class LockBusyError(Exception):
    """Another process holds the lock."""


@contextmanager
def hold(path: Path, *, wait: bool = False) -> Generator[None]:
    """Hold the lock at `path` for the duration of the block.

    If another process holds it, raise LockBusyError once it has held it for PROBE_GRACE_SECONDS, or with `wait` block
    until it is free.

    Raises:
        LockBusyError: Another process holds the lock and `wait` is not set.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    # Python opens files non-inheritable, so the agents a tick runs do not hold the lock after the tick exits.
    with path.open("a+") as f:
        if wait:
            fcntl.flock(f, fcntl.LOCK_EX)
        elif not _lock_now(f.fileno()):
            raise LockBusyError(f"{path} is held by another process")
        try:
            # The pid is for a human reading the file; the flock is what counts.
            f.seek(0)
            f.truncate()
            f.write(f"{os.getpid()}\n")
            f.flush()
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def take(path: Path) -> int:
    """Take the lock at `path` without waiting and return the open fd that holds it.

    The lock is released once every copy of the fd is closed, in this process or any child it was passed to, however
    that process exits. `procs.SubprocessRunner.spawn` passes one to the child it starts, so the child holds the lock
    for its whole life.

    Returns:
        The fd, open on `path` and not inheritable.

    Raises:
        LockBusyError: Another process holds it.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        taken = _lock_now(fd)
    except BaseException:
        os.close(fd)
        raise
    if not taken:
        os.close(fd)
        raise LockBusyError(f"{path} is held by another process")
    return fd


def held(path: Path) -> bool:
    """Return whether some process holds the lock at `path`. A lock with no file is held by nobody."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return False
    # Closing the fd releases the lock, if this took it.
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(fd)
    return False


def _lock_now(fd: int) -> bool:
    """Take the exclusive lock on `fd` without waiting on a holder, past a `held` test of it in that instant.

    Returns:
        Whether it was taken: False once PROBE_GRACE_SECONDS have passed with another process holding it.
    """
    deadline = time.monotonic() + PROBE_GRACE_SECONDS
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(PROBE_RETRY_SECONDS)
        else:
            return True
