"""What the machine has left and which programs have the rest, through the Windows API.

A game VM has run short of memory before, and from its host only the VM's total can be
seen. Read-only. Everywhere but on Windows there is no answer: ``memory`` is None.
"""

from __future__ import annotations

import ctypes
import math
import sys
import threading
from collections.abc import Callable, Iterable, Iterator
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import PureWindowsPath
from typing import Any

from maple_contracts.api.v1 import MachineMemory, MemoryResponse, ProcessMemory
from maple_core.timing import SYSTEM_CLOCK, Clock

from .text import sendable

MB = 2**20
QUERY_LIMITED = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION: enough for the name and the counters
MAX_PROCESSES = 4096
MAX_PATH = 1024
KEEP_S = 1.0


class MemoryStatus(ctypes.Structure):
    """``MEMORYSTATUSEX``."""

    _fields_ = [
        ("length", wintypes.DWORD),
        ("load", wintypes.DWORD),
        *((name, ctypes.c_ulonglong) for name in ("total_physical", "free_physical", "total_commit", "free_commit")),
        *((name, ctypes.c_ulonglong) for name in ("total_virtual", "free_virtual", "free_extended")),
    ]


class MemoryCounters(ctypes.Structure):
    """``PROCESS_MEMORY_COUNTERS_EX``."""

    _fields_ = [
        ("length", wintypes.DWORD),
        ("page_faults", wintypes.DWORD),
        *((name, ctypes.c_size_t) for name in ("peak_working_set", "working_set")),
        *((name, ctypes.c_size_t) for name in ("peak_paged", "paged", "peak_nonpaged", "nonpaged")),
        *((name, ctypes.c_size_t) for name in ("pagefile", "peak_pagefile", "private")),
    ]


@dataclass(frozen=True, slots=True)
class Usage:
    """One process: its program's name, the memory it uses now and what it has been promised, in bytes."""

    name: str
    working_set: int
    private: int


class MemoryReader:
    """Reads the machine's memory, and keeps each reading for a second.

    So a page that many clients poll walks the processes once a second, however many they are.
    """

    def __init__(self, look: Callable[[], MemoryResponse] | None = None, clock: Clock = SYSTEM_CLOCK) -> None:
        self._look = look or system_look()
        self._clock = clock
        self._lock = threading.Lock()
        self._read_at = -math.inf
        self._reading = MemoryResponse(memory=None, processes=[])

    def read(self, top: int) -> MemoryResponse:
        """The machine's memory and the ``top`` programs with most private memory, biggest first.

        All processes of one name are one entry. A process this user may not look at is left out.
        """
        with self._lock:
            now = self._clock.now()
            if now - self._read_at >= KEEP_S:
                self._reading, self._read_at = self._look(), now
            reading = self._reading
        return MemoryResponse(memory=reading.memory, processes=reading.processes[:top])


def system_look() -> Callable[[], MemoryResponse]:
    """What reads this system's memory and all of its programs. Its libraries are loaded here, once."""
    if sys.platform != "win32":
        return lambda: MemoryResponse(memory=None, processes=[])
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # our own: ``ctypes.windll`` is shared
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    _declare(kernel32, psapi)
    return lambda: MemoryResponse(memory=_machine(kernel32), processes=by_program(_processes(kernel32, psapi)))


def _declare(kernel32: Any, psapi: Any) -> None:
    """The types of every function used: without them ctypes takes a handle for a 32-bit number."""
    handle, number, flag, pointer = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, ctypes.POINTER
    for function, result, arguments in (
        (kernel32.GlobalMemoryStatusEx, flag, [pointer(MemoryStatus)]),
        (kernel32.OpenProcess, handle, [number, flag, number]),
        (kernel32.CloseHandle, flag, [handle]),
        (kernel32.QueryFullProcessImageNameW, flag, [handle, number, wintypes.LPWSTR, pointer(number)]),
        (psapi.EnumProcesses, flag, [pointer(number), number, pointer(number)]),
        (psapi.GetProcessMemoryInfo, flag, [handle, pointer(MemoryCounters), number]),
    ):
        function.restype, function.argtypes = result, arguments


def by_program(processes: Iterable[Usage]) -> list[ProcessMemory]:
    """The program names by private memory, biggest first, each with all its processes added up."""
    programs: dict[str, list[Usage]] = {}
    for process in processes:
        programs.setdefault(process.name, []).append(process)
    private = {name: sum(process.private for process in group) for name, group in programs.items()}
    return [
        ProcessMemory(
            name=sendable(name),
            processes=len(programs[name]),
            working_set_mb=round(sum(process.working_set for process in programs[name]) / MB),
            private_mb=round(private[name] / MB),
        )
        for name in sorted(private, key=lambda name: private[name], reverse=True)
    ]


def _machine(kernel32: Any) -> MachineMemory | None:
    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return MachineMemory(
        total_mb=round(status.total_physical / MB),
        free_mb=round(status.free_physical / MB),
        used_percent=status.load,
        commit_mb=round((status.total_commit - status.free_commit) / MB),
        commit_limit_mb=round(status.total_commit / MB),
    )


def _processes(kernel32: Any, psapi: Any) -> Iterator[Usage]:
    ids = (wintypes.DWORD * MAX_PROCESSES)()
    used = wintypes.DWORD()
    if not psapi.EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(used)):
        return
    for process_id in ids[: used.value // ctypes.sizeof(wintypes.DWORD)]:
        usage = _with_process(kernel32, process_id, lambda handle: _usage(kernel32, psapi, handle))
        if usage is not None:
            yield usage


def _with_process(kernel32: Any, process_id: int, look: Callable[[int], Usage | None]) -> Usage | None:
    handle = kernel32.OpenProcess(QUERY_LIMITED, False, process_id)
    if not handle:
        return None
    try:
        return look(handle)
    finally:
        kernel32.CloseHandle(handle)


def _usage(kernel32: Any, psapi: Any, handle: int) -> Usage | None:
    counters = MemoryCounters()
    counters.length = ctypes.sizeof(counters)
    if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.length):
        return None
    path = ctypes.create_unicode_buffer(MAX_PATH)
    size = wintypes.DWORD(MAX_PATH)
    if not kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
        return None
    return Usage(PureWindowsPath(path.value).name, counters.working_set, counters.private)
