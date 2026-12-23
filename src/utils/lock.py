"""Make sure only one copy of the agent runs at a time (Windows file lock)."""
import msvcrt
import sys

from src.config import ROOT

LOCK_FILE = ROOT / ".agent.lock"


class SingleInstance:
    """with SingleInstance(): ...  Exits with code 1 if another copy already holds the lock.

    Windows releases the lock itself if the process crashes, so a stale lock file is harmless.
    """

    def __init__(self, path=LOCK_FILE):
        self.path = path
        self._file = None

    def __enter__(self):
        self._file = open(self.path, "a+")
        self._file.seek(0)  # lock and unlock must cover the same byte
        try:
            msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            self._file.close()
            print("Agent is already running. Exiting.")
            sys.exit(1)
        return self

    def __exit__(self, *exc):
        self._file.seek(0)
        msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
        self._file.close()
        return False
