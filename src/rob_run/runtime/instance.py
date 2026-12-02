"""Single-instance lock. The operating system releases it when the process ends, even by force."""

from __future__ import annotations

import msvcrt
import os
from pathlib import Path


class AlreadyRunning(RuntimeError):
    """Raised when another instance holds the lock."""


class InstanceLock:
    """Exclusive lock on one byte of a file."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._fd: int | None = None

    def acquire(self) -> None:
        """Take the lock or raise AlreadyRunning."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self._path, os.O_RDWR | os.O_CREAT)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            os.close(fd)
            raise AlreadyRunning("ROB RUN Intelligence is already running.") from exc
        self._fd = fd

    def release(self) -> None:
        """Release the lock if it is held."""
        if self._fd is not None:
            os.lseek(self._fd, 0, os.SEEK_SET)
            msvcrt.locking(self._fd, msvcrt.LK_UNLCK, 1)
            os.close(self._fd)
            self._fd = None
