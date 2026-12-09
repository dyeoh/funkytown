"""What the machine has left and who has the rest, for the logs and the status server.

The guests ran short of memory (2026-12-09: each wanted 9-10 GB with 6 GB
assigned), and from the host only a VM's total can be seen. Read-only, through
the Windows API (no extra package); every function gives None or an empty
list where it cannot work.
"""

import ctypes
import os
from ctypes import wintypes

MB = 2 ** 20
_QUERY_LIMITED = 0x1000          # PROCESS_QUERY_LIMITED_INFORMATION: enough for the name and the counters
_MAX_PROCESSES = 4096
_MAX_PATH = 1024


class _MemoryStatus(ctypes.Structure):
    _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong),
                ('total_phys', ctypes.c_ulonglong), ('avail_phys', ctypes.c_ulonglong),
                ('total_page', ctypes.c_ulonglong), ('avail_page', ctypes.c_ulonglong),
                ('total_virtual', ctypes.c_ulonglong), ('avail_virtual', ctypes.c_ulonglong),
                ('avail_extended', ctypes.c_ulonglong)]


class _ProcessMemory(ctypes.Structure):      # PROCESS_MEMORY_COUNTERS_EX
    _fields_ = [('cb', wintypes.DWORD), ('page_faults', wintypes.DWORD),
                ('peak_working_set', ctypes.c_size_t), ('working_set', ctypes.c_size_t),
                ('quota_peak_paged', ctypes.c_size_t), ('quota_paged', ctypes.c_size_t),
                ('quota_peak_nonpaged', ctypes.c_size_t), ('quota_nonpaged', ctypes.c_size_t),
                ('pagefile', ctypes.c_size_t), ('peak_pagefile', ctypes.c_size_t),
                ('private', ctypes.c_size_t)]


def _status():
    status = _MemoryStatus()
    status.length = ctypes.sizeof(_MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return status


def free_memory_mb():
    """Physical memory free on this machine in MB, or None where it cannot be read."""
    try:
        status = _status()
    except (AttributeError, OSError):
        return None
    return None if status is None else round(status.avail_phys / MB)


def memory_status():
    """This machine's memory in MB: installed, free, promised to programs (commit) and its limit; or None.

    Commit above the installed memory means the page file is in use: what
    Hyper-V reports as a guest's demand.
    """
    try:
        status = _status()
    except (AttributeError, OSError):
        return None
    if status is None:
        return None
    return {'total_mb': round(status.total_phys / MB), 'free_mb': round(status.avail_phys / MB),
            'used_percent': int(status.load),
            'commit_mb': round((status.total_page - status.avail_page) / MB),
            'commit_limit_mb': round(status.total_page / MB)}


def top_processes(count=15):
    """The COUNT program names using most memory, biggest first.

    One entry per name (all its processes together): how many, their working
    set (memory in use now) and private memory (what they have been promised),
    in MB. Processes this user may not look at are left out.
    """
    try:
        processes = _processes()
    except (AttributeError, OSError):
        return []
    by_name = {}
    for name, working_set, private in processes:
        blank = {'name': name, 'processes': 0, 'working_set_mb': 0.0, 'private_mb': 0.0}
        entry = by_name.setdefault(name, blank)
        entry['processes'] += 1
        entry['working_set_mb'] += working_set / MB
        entry['private_mb'] += private / MB
    ranked = sorted(by_name.values(), key=lambda entry: entry['private_mb'], reverse=True)[:max(0, count)]
    for entry in ranked:
        entry['working_set_mb'] = round(entry['working_set_mb'])
        entry['private_mb'] = round(entry['private_mb'])
    return ranked


def _processes():
    """(image name, working set bytes, private bytes) of every process that can be opened."""
    kernel32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                    ctypes.POINTER(wintypes.DWORD)]
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessMemory), wintypes.DWORD]
    ids = (wintypes.DWORD * _MAX_PROCESSES)()
    used = wintypes.DWORD()
    if not psapi.EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(used)):
        return []
    found = []
    for pid in ids[:used.value // ctypes.sizeof(wintypes.DWORD)]:
        handle = kernel32.OpenProcess(_QUERY_LIMITED, False, pid)
        if not handle:
            continue
        try:
            entry = _process_entry(kernel32, psapi, handle)
        finally:
            kernel32.CloseHandle(handle)
        if entry is not None:
            found.append(entry)
    return found


def _process_entry(kernel32, psapi, handle):
    counters = _ProcessMemory()
    counters.cb = ctypes.sizeof(_ProcessMemory)
    if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
        return None
    path = ctypes.create_unicode_buffer(_MAX_PATH)
    size = wintypes.DWORD(_MAX_PATH)
    if not kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
        return None
    return os.path.basename(path.value), counters.working_set, counters.private
