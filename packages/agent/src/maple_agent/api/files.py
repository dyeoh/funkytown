"""The saved screenshots, recordings and earlier logs, read-only.

A client names a file by three segments. They are only ever compared with the names a folder
really has: nothing a client sent is joined to a path, so ``..``, a drive, a device name or an
alternate data stream names nothing here, whatever Windows would make of it.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from maple_contracts.api.v1 import PATH_PARAMETERS
from maple_vision.capture.replay import PARTIAL_SUFFIX
from pydantic import TypeAdapter, ValidationError

SERVED_SUFFIXES = (".png", ".jpg", ".json", ".jsonl", ".npz", ".log")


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

    def listing(self) -> dict[str, list[str]]:
        """File names by ``<root>/<folder>``, sorted. A folder still being recorded is left out."""
        return {
            f"{root}/{folder.name}": sorted(file.name for file in self._files(folder.path))
            for root, path in self._roots.items()
            for folder in sorted(self._folders(path), key=lambda entry: entry.name)
        }

    def open(self, root: str, folder: str, name: str) -> OpenFile | None:
        """One file of the listing, or None when the listing has no such file."""
        path = self._roots.get(root)
        folders = [] if path is None else self._folders(path)
        inside = next((entry.path for entry in folders if entry.name == folder), None)
        files = [] if inside is None else self._files(inside)
        found = next((entry.path for entry in files if entry.name == name), None)
        if found is None:
            return None
        try:
            file = Path(found).open("rb")  # noqa: SIM115 (the connection closes it when it is sent)
        except OSError:  # removed since, or held by whoever writes it
            return None
        return OpenFile(file, os.fstat(file.fileno()).st_size)

    def _folders(self, path: str | Path) -> list[os.DirEntry[str]]:
        found = self._entries(path)
        return [
            entry for entry in found if entry.is_dir(follow_symlinks=False) and not entry.name.endswith(PARTIAL_SUFFIX)
        ]

    def _files(self, path: str) -> list[os.DirEntry[str]]:
        found = [entry for entry in self._entries(path) if entry.name.endswith(SERVED_SUFFIXES)]
        return [entry for entry in found if entry.is_file(follow_symlinks=False)]

    def _entries(self, path: str | Path) -> list[os.DirEntry[str]]:
        """What a folder holds under names the route can carry; nothing when there is no such folder."""
        entries: list[os.DirEntry[str]] = []
        with suppress(OSError), os.scandir(path) as found:
            entries.extend(entry for entry in found if self._can_be_asked_for(entry.name))
        return entries

    def _can_be_asked_for(self, name: str) -> bool:
        try:
            self._segment.validate_python(name)
        except ValidationError:
            return False
        return True
