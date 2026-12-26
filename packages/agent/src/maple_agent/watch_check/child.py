"""The agent as a child process: below normal priority, measured, and never left behind.

The child is put into a Windows job object that ends everything in it when its last handle closes.
Only this process holds that handle, so the agent ends with it however it ends: normally, by an
error, by the closing of its window or by the task manager.
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
from collections.abc import Mapping, Sequence
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import IO, Any, Self

from maple_core.errors import MapleError

from ..api.machine import MB, MemoryCounters

NOT_WINDOWS = "the check runs on a game machine, which is Windows"
KILL_ON_JOB_CLOSE = 0x2000
EXTENDED_LIMITS = 9  # JobObjectExtendedLimitInformation
BELOW_NORMAL = 0x4000
OWN_GROUP = 0x200  # Ctrl+C in the window reaches the check, which then stops the agent, and not the agent itself
TICKS_PER_S = 10_000_000  # of a FILETIME
KILLED_WITHIN_S = 5.0


class ChildError(MapleError):
    """The child could not be started as it must be."""


class BasicLimits(ctypes.Structure):
    """``JOBOBJECT_BASIC_LIMIT_INFORMATION``."""

    _fields_ = [
        ("process_time", ctypes.c_int64),
        ("job_time", ctypes.c_int64),
        ("flags", wintypes.DWORD),
        ("minimum_working_set", ctypes.c_size_t),
        ("maximum_working_set", ctypes.c_size_t),
        ("active_processes", wintypes.DWORD),
        ("affinity", ctypes.c_size_t),
        ("priority_class", wintypes.DWORD),
        ("scheduling_class", wintypes.DWORD),
    ]


class ExtendedLimits(ctypes.Structure):
    """``JOBOBJECT_EXTENDED_LIMIT_INFORMATION``."""

    _fields_ = [
        ("basic", BasicLimits),
        ("io", ctypes.c_uint64 * 6),
        *((name, ctypes.c_size_t) for name in ("process_memory", "job_memory", "peak_process", "peak_job")),
    ]


@dataclass(frozen=True, slots=True)
class Use:
    """What the child takes: its private memory now and at its highest, and the processor time so far."""

    private_mb: float
    peak_private_mb: float
    processor_s: float


def _windows() -> tuple[Any, Any]:
    """kernel32 and psapi with the types of what is used here. Our own: ``ctypes.windll`` is shared."""
    if sys.platform != "win32":
        raise ChildError(NOT_WINDOWS)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    handle, number, flag, pointer = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, ctypes.POINTER
    times = [pointer(wintypes.FILETIME)] * 4
    for function, result, arguments in (
        (kernel32.CreateJobObjectW, handle, [ctypes.c_void_p, wintypes.LPCWSTR]),
        (kernel32.SetInformationJobObject, flag, [handle, ctypes.c_int, ctypes.c_void_p, number]),
        (kernel32.AssignProcessToJobObject, flag, [handle, handle]),
        (kernel32.CloseHandle, flag, [handle]),
        (kernel32.GetCurrentProcess, handle, []),
        (kernel32.SetPriorityClass, flag, [handle, number]),
        (kernel32.GetProcessTimes, flag, [handle, *times]),
        (psapi.GetProcessMemoryInfo, flag, [handle, pointer(MemoryCounters), number]),
    ):
        function.restype, function.argtypes = result, arguments
    return kernel32, psapi


def _last_error() -> int:
    return ctypes.get_last_error() if sys.platform == "win32" else 0


def step_back() -> None:
    """Put this process below normal priority. What it starts begins there too."""
    kernel32, _ = _windows()
    kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), BELOW_NORMAL)


class Job:
    """A job object that ends its processes when it is closed, or when this process ends."""

    def __init__(self) -> None:
        self._kernel32, _ = _windows()
        self._handle: int | None = self._kernel32.CreateJobObjectW(None, None)
        limits = ExtendedLimits()
        limits.basic.flags = KILL_ON_JOB_CLOSE
        size = ctypes.sizeof(limits)
        if not self._handle or not self._kernel32.SetInformationJobObject(
            self._handle, EXTENDED_LIMITS, ctypes.byref(limits), size
        ):
            self.close()
            raise ChildError(f"Windows gave no job object (error {_last_error()})")

    def take(self, process: int) -> None:
        """Put the process with this handle into the job."""
        if not self._kernel32.AssignProcessToJobObject(self._handle, process):
            raise ChildError(f"the agent could not be bound to this window (error {_last_error()})")

    def close(self) -> None:
        """End what is in it."""
        if self._handle:
            self._kernel32.CloseHandle(self._handle)
            self._handle = None


class Child:
    """The running child. Leaving the ``with`` block ends it if it still runs."""

    def __init__(self, command: Sequence[str], environment: Mapping[str, str], output: Path) -> None:
        self._kernel32, self._psapi = _windows()
        self._job = Job()
        self._output: IO[bytes] = output.open("wb")  # what it says before its own log is open
        try:
            self._process = subprocess.Popen(  # noqa: S603 (our own interpreter and module)
                list(command),
                env=dict(environment),
                stdin=subprocess.DEVNULL,
                stdout=self._output,
                stderr=subprocess.STDOUT,
                creationflags=BELOW_NORMAL | OWN_GROUP,
            )
        except OSError as exc:
            self._close()
            raise ChildError(f"the agent could not be started: {type(exc).__name__}") from None
        self._handle = int(self._process._handle)  # type: ignore[attr-defined]  # noqa: SLF001 (it has no public name)
        try:
            self._job.take(self._handle)
        except ChildError:
            self.end()
            raise

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None
    ) -> None:
        self.end()

    @property
    def pid(self) -> int:
        """Its process id."""
        return self._process.pid

    @property
    def exit_code(self) -> int | None:
        """None while it runs."""
        return self._process.poll()

    def use(self) -> Use | None:
        """What it takes; None when Windows does not say."""
        counters = MemoryCounters()
        counters.length = ctypes.sizeof(counters)
        times = [wintypes.FILETIME() for _ in range(4)]  # created, ended, kernel, user
        read = self._psapi.GetProcessMemoryInfo(self._handle, ctypes.byref(counters), counters.length)
        if not read or not self._kernel32.GetProcessTimes(self._handle, *(ctypes.byref(time) for time in times)):
            return None
        ticks = sum((time.dwHighDateTime << 32) + time.dwLowDateTime for time in times[2:])
        return Use(counters.private / MB, counters.peak_pagefile / MB, ticks / TICKS_PER_S)

    def wait(self, timeout_s: float) -> bool:
        """True when it has ended within ``timeout_s``."""
        try:
            self._process.wait(timeout_s)
        except subprocess.TimeoutExpired:
            return False
        return True

    def end(self) -> bool:
        """End it now if it still runs, and let go of everything. True when nothing is left of it."""
        if self.exit_code is None:
            self._process.kill()
        ended = self.wait(KILLED_WITHIN_S)
        self._close()
        return ended

    def _close(self) -> None:
        self._job.close()
        self._output.close()
