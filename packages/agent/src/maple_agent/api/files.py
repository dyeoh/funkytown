"""The saved screenshots, recordings and earlier logs, read-only.

A client names a file by three segments. They are only ever compared with the names a folder
really has: nothing a client sent is joined to a path, so ``..``, a drive, a device name or an
alternate data stream names nothing here, whatever Windows would make of it. A link, a junction
or a mount point is not followed: it is as if it were not there.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Iterator, Mapping
from contextlib import suppress
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import BinaryIO

from maple_contracts.api.v1 import PATH_PARAMETERS, DebugFilesResponse
from maple_vision.capture.replay import PARTIAL_SUFFIX
from pydantic import TypeAdapter, ValidationError

SERVED_SUFFIXES = (".png", ".jpg", ".json", ".jsonl", ".npz", ".log")
MAX_LISTED = 5000  # folders and files together, as the contract says
OPEN_FLAGS = os.O_RDONLY | sum(getattr(os, name, 0) for name in ("O_BINARY", "O_NOFOLLOW", "O_NONBLOCK"))
"""Not every system has each: bytes as they are, no link at the end, and no waiting for a pipe's writer."""


@dataclass(frozen=True, slots=True)
class OpenFile:
    """A file being served. Whoever gets it closes it."""

    file: BinaryIO
    size: int  # when it was opened: one that is still growing is sent up to here


class DebugFiles:
    """The files two levels below a few folders the agent names, such as ``{"debug": logs/debug}``."""

    def __init__(self, roots: Mapping[str, Path]) -> None:
        names: TypeAdapter[str] = TypeAdapter(PATH_PARAMETERS["root"])
        self._roots = {names.validate_python(name): folder for name, folder in roots.items()}
        self._segment: TypeAdapter[str] = TypeAdapter(PATH_PARAMETERS["name"])

    def listing(self) -> DebugFilesResponse:
        """File names by ``<root>/<folder>``, sorted. A folder still being recorded is left out."""
        listed: dict[str, list[str]] = {}
        left = MAX_LISTED
        for root, path in self._roots.items():
            folders = [entry for entry in islice(_folders(path), MAX_LISTED + 1) if self._can_be_asked_for(entry.name)]
            for folder in sorted(folders, key=lambda entry: entry.name):
                if left <= 0:
                    return DebugFilesResponse(folders=listed, truncated=True)
                left -= 1  # for the folder
                names = (entry.name for entry in _files(folder.path) if self._can_be_asked_for(entry.name))
                found = list(islice(names, left + 1))
                listed[f"{root}/{folder.name}"] = sorted(found[:left])
                if len(found) > left:
                    return DebugFilesResponse(folders=listed, truncated=True)
                left -= len(found)
        return DebugFilesResponse(folders=listed)

    def open(self, root: str, folder: str, name: str) -> OpenFile | None:
        """One file of the listing, or None when there is no such file."""
        path = self._roots.get(root)
        if path is None or not (self._can_be_asked_for(folder) and self._can_be_asked_for(name)):
            return None
        inside = next((entry for entry in _folders(path) if entry.name == folder), None)
        found = None if inside is None else next((e for e in _files(inside.path) if e.name == name), None)
        if inside is None or found is None:
            return None
        with suppress(OSError):  # removed since, or held by whoever writes it
            return _open_seen(inside.path, found.path)
        return None

    def _can_be_asked_for(self, name: str) -> bool:
        """True for a name the route can carry."""
        try:
            self._segment.validate_python(name)
        except ValidationError:
            return False
        return True


def _folders(path: str | Path) -> Iterator[os.DirEntry[str]]:
    for entry in _entries(path):
        if entry.is_dir(follow_symlinks=False) and not entry.name.endswith(PARTIAL_SUFFIX):
            yield entry


def _files(path: str) -> Iterator[os.DirEntry[str]]:
    for entry in _entries(path):
        if entry.name.endswith(SERVED_SUFFIXES) and entry.is_file(follow_symlinks=False):
            yield entry


def _entries(path: str | Path) -> Iterator[os.DirEntry[str]]:
    """What a folder holds, without anything that leads elsewhere; nothing when there is no such folder."""
    with suppress(OSError), os.scandir(path) as found:
        for entry in found:
            if _stays_here(entry):
                yield entry


def _stays_here(entry: os.DirEntry[str]) -> bool:
    try:
        return not _leads_elsewhere(entry.stat(follow_symlinks=False))
    except OSError:  # removed since the folder was read
        return False


def _leads_elsewhere(info: os.stat_result) -> bool:
    """True for a link and, on Windows, for every other reparse point, such as a junction (which is no "link")."""
    attributes = getattr(info, "st_file_attributes", 0)
    return stat.S_ISLNK(info.st_mode) or bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _open_seen(folder: str, path: str) -> OpenFile | None:
    """``path`` opened, if what was opened is the plain file that is there under that name.

    The entry is looked at before and the handle after the opening, and the folder on both sides, so
    that nothing swapped in between is served.
    """
    folder_before, before = os.lstat(folder), os.lstat(path)
    if _leads_elsewhere(folder_before) or _leads_elsewhere(before) or not stat.S_ISREG(before.st_mode):
        return None
    file = os.fdopen(os.open(path, OPEN_FLAGS), "rb")
    after, folder_after = os.fstat(file.fileno()), os.lstat(folder)
    same = os.path.samestat(before, after) and os.path.samestat(folder_before, folder_after)
    if same and stat.S_ISREG(after.st_mode) and not _leads_elsewhere(after) and not _leads_elsewhere(folder_after):
        return OpenFile(file, after.st_size)
    file.close()
    return None
