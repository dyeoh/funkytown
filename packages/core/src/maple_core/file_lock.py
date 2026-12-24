"""A lock between processes: a file that the operating system locks, and unlocks when its holder dies.

Whoever may open the file may hold the lock, so it lies in a folder that is as private as what it
guards. The file stays behind, empty: removing it would let two holders lock two different files.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from .timing import DEFAULT_POLL_S, Deadline, sleep

if sys.platform == "win32":
    import errno
    import msvcrt

    def _try_lock(handle: int) -> bool:
        try:
            msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)  # one byte, which need not exist
        except OSError as exc:
            if exc.errno in {errno.EACCES, errno.EDEADLOCK}:
                return False
            raise
        return True
else:
    import fcntl

    def _try_lock(handle: int) -> bool:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True


@contextmanager
def file_lock(path: Path, deadline: Deadline) -> Generator[None, None, None]:
    """Hold the lock on ``path``, which is made when it is missing, for the length of the block.

    It keeps out other processes, and other threads of this one. ``WaitTimeoutError`` when somebody
    else holds it until the deadline, and an ``OSError`` when it cannot be had at all.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        while not _try_lock(handle):
            deadline.check("a file lock")
            sleep(DEFAULT_POLL_S)
        yield
    finally:
        os.close(handle)  # this gives the lock back
