"""The agent as a child process: below normal priority, measured, and never left behind.

This process puts itself into a Windows job object that ends everything in it when its last handle
closes, and only then starts the agent, which is born inside. Only this process holds the handle, so there
is no moment in which the agent could outlive it, however it ends: normally, by an error, by the
closing of its window or by the task manager. The window's own ``cmd`` is not in the job and stays.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
from collections.abc import Mapping, Sequence
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType, TracebackType
from typing import Any, Self

from maple_core.errors import MapleError
from maple_core.timing import DEFAULT_POLL_S, Deadline, sleep

from ..api.machine import MB, MemoryCounters

NOT_WINDOWS = "the check runs on a game machine, which is Windows"
KILL_ON_JOB_CLOSE = 0x2000
EXTENDED_LIMITS = 9  # JobObjectExtendedLimitInformation
PROCESS_IDS = 3  # JobObjectBasicProcessIdList
MAX_IN_JOB = 64
BELOW_NORMAL = 0x4000
PRIORITIES = MappingProxyType({0x40: "idle", BELOW_NORMAL: "below_normal", 0x20: "normal", 0x8000: "above_normal"})
OWN_GROUP = 0x200  # Ctrl+C in the window reaches the check, which then stops the agent, and not the agent itself
TERMINATE = 0x0001
ENDED_BY_CHECK = 1
TICKS_PER_S = 10_000_000  # of a FILETIME
KILLED_WITHIN_S = 5.0
SAID_BYTES = 1024 * 1024  # kept of what the child writes to its console; its own log has the rest
BLOCK_BYTES = 64 * 1024


class ChildError(MapleError):
    """The child could not be started as it must be. The text is the check's own."""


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


class ProcessIds(ctypes.Structure):
    """``JOBOBJECT_BASIC_PROCESS_ID_LIST``, with room for ``MAX_IN_JOB``."""

    _fields_ = [("assigned", wintypes.DWORD), ("listed", wintypes.DWORD), ("ids", ctypes.c_size_t * MAX_IN_JOB)]


@dataclass(frozen=True, slots=True)
class Use:
    """What the child takes: its private memory now and at its highest, and the processor time so far."""

    private_mb: float
    peak_private_mb: float
    processor_s: float


def windows_calls() -> tuple[Any, Any]:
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
        (kernel32.QueryInformationJobObject, flag, [handle, ctypes.c_int, ctypes.c_void_p, number, ctypes.c_void_p]),
        (kernel32.AssignProcessToJobObject, flag, [handle, handle]),
        (kernel32.CloseHandle, flag, [handle]),
        (kernel32.OpenProcess, handle, [number, flag, number]),
        (kernel32.TerminateProcess, flag, [handle, wintypes.UINT]),
        (kernel32.GetCurrentProcess, handle, []),
        (kernel32.SetPriorityClass, flag, [handle, number]),
        (kernel32.GetPriorityClass, number, [handle]),
        (kernel32.GetProcessTimes, flag, [handle, *times]),
        (psapi.GetProcessMemoryInfo, flag, [handle, pointer(MemoryCounters), number]),
    ):
        function.restype, function.argtypes = result, arguments
    return kernel32, psapi


def _last_error() -> int:
    return ctypes.get_last_error() if sys.platform == "win32" else 0


def step_back() -> bool:
    """Put this process below normal priority, as what it starts will be. False when Windows does not."""
    kernel32, _ = windows_calls()
    return bool(kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), BELOW_NORMAL))


class Job:
    """The job object this process has put itself into. It is never closed: its end is this process's end."""

    def __init__(self) -> None:
        """Make it and go into it. ``ChildError`` when Windows refuses, with nothing left behind."""
        self._kernel32, _ = windows_calls()
        handle = self._kernel32.CreateJobObjectW(None, None)
        limits = ExtendedLimits()
        limits.basic.flags = KILL_ON_JOB_CLOSE
        size, me = ctypes.sizeof(limits), self._kernel32.GetCurrentProcess()
        try:
            ready = handle and self._kernel32.SetInformationJobObject(
                handle, EXTENDED_LIMITS, ctypes.byref(limits), size
            )
            if not ready or not self._kernel32.AssignProcessToJobObject(handle, me):
                raise ChildError(f"the agent could not be bound to this window (error {_last_error()})")
        except BaseException:
            if handle:
                self._kernel32.CloseHandle(handle)  # this process is not in it: nothing ends
            raise
        self._handle: int = handle

    def others(self) -> tuple[int, ...]:
        """The ids of the processes in it besides this one."""
        listed = ProcessIds()
        size = ctypes.sizeof(listed)
        if not self._kernel32.QueryInformationJobObject(self._handle, PROCESS_IDS, ctypes.byref(listed), size, None):
            raise ChildError(f"Windows does not say what still runs (error {_last_error()})")
        return tuple(number for number in listed.ids[: listed.listed] if number != os.getpid())

    def end_others(self) -> None:
        """End everything in it but this process."""
        for number in self.others():
            process = self._kernel32.OpenProcess(TERMINATE, False, number)
            if process:
                self._kernel32.TerminateProcess(process, ENDED_BY_CHECK)
                self._kernel32.CloseHandle(process)


class Child:
    """The running child. Leaving the ``with`` block ends it if it still runs."""

    def __init__(self, command: Sequence[str], environment: Mapping[str, str], output: Path, job: Job) -> None:
        self._kernel32, self._psapi = windows_calls()
        self._job = job
        output.write_bytes(b"")  # before anything runs: a folder that cannot be written is said now
        try:
            self._process = subprocess.Popen(  # noqa: S603 (our own interpreter and module)
                list(command),
                env=dict(environment),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                creationflags=BELOW_NORMAL | OWN_GROUP,
            )
            self._handle = int(self._process._handle)  # type: ignore[attr-defined]  # noqa: SLF001 (it has no public name)
            threading.Thread(target=self._listen, args=(output,), name="check-console", daemon=True).start()
        except OSError as exc:
            job.end_others()
            raise ChildError(f"the agent could not be started ({type(exc).__name__})") from None
        except BaseException:
            job.end_others()  # it may run although nobody was told its number
            raise

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None
    ) -> None:
        self.end()

    def _listen(self, output: Path) -> None:
        """Keep the beginning of what the child says, and read on: a full pipe would hold it up."""
        said, room = self._process.stdout, SAID_BYTES
        if said is None:
            return
        with output.open("ab") as file:
            while block := os.read(said.fileno(), BLOCK_BYTES):
                file.write(block[:room])
                file.flush()
                room = max(0, room - len(block))

    @property
    def pid(self) -> int:
        """Its process id."""
        return self._process.pid

    @property
    def exit_code(self) -> int | None:
        """None while it runs."""
        return self._process.poll()

    @property
    def priority(self) -> str:
        """Its priority class, as Windows has it."""
        return PRIORITIES.get(self._kernel32.GetPriorityClass(self._handle), "unknown")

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
        """End it now if it still runs, with whatever it started. True when only this process is left in the job."""
        try:
            if self.exit_code is None:
                self._process.kill()
        finally:
            self._job.end_others()
        self.wait(KILLED_WITHIN_S)
        deadline = Deadline.after(KILLED_WITHIN_S)
        while self._job.others() and not deadline.expired:
            sleep(DEFAULT_POLL_S)
        return not self._job.others()
