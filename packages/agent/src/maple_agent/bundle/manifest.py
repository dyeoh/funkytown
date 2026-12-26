"""What is in a bundle, and whether it is all still there and unchanged.

``bundle_manifest.json`` lists every file with its size and SHA-256. The build stamp beside it holds
the SHA-256 of that list, so the stamp an agent reports names the exact files it was made of.
"""

from __future__ import annotations

import hashlib
import stat
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

from maple_contracts.common import BuildStamp
from maple_core.errors import MapleError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..api.version import BUILD_STAMP

MANIFEST = "bundle_manifest.json"
UNLISTED = frozenset({MANIFEST, BUILD_STAMP})  # neither can hold its own hash
REPARSE_POINT = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT
SHOWN_PROBLEMS = 20
CHUNK_BYTES = 1 << 20


class BundleError(MapleError):
    """The folder is no bundle, or not the one that was built."""


class BundleFile(BaseModel):
    """One file. ``path`` is relative to the bundle's folder, with forward slashes."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    path: Annotated[str, Field(min_length=1)]
    size: Annotated[int, Field(ge=0)]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class BundleManifest(BaseModel):
    """``bundle_manifest.json``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = 1
    files: tuple[BundleFile, ...]


def sha256_of(path: Path) -> str:
    """The file's SHA-256, read in blocks."""
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while block := file.read(CHUNK_BYTES):
            digest.update(block)
    return digest.hexdigest()


def _is_link(path: Path) -> bool:
    """True for a symbolic link, a junction and every other kind of redirection."""
    found = path.lstat()
    redirects = getattr(found, "st_file_attributes", 0) & REPARSE_POINT
    return bool(redirects) or stat.S_ISLNK(found.st_mode)


def files_in(root: Path) -> list[str]:
    """Every file of the bundle that the manifest is to list, in order. No link is followed: it is listed itself."""
    found: list[str] = []
    folders = [root]
    while folders:
        for path in folders.pop().iterdir():
            if path.is_dir() and not _is_link(path):
                folders.append(path)
            else:
                found.append(path.relative_to(root).as_posix())
    return sorted(name for name in found if name.casefold() not in UNLISTED)


def seal(root: Path, stamp: BuildStamp) -> BuildStamp:
    """Write the manifest of what is in ``root``, and ``stamp`` with the manifest's hash: a build's last step."""
    files = tuple(
        BundleFile(path=name, size=(root / name).stat().st_size, sha256=sha256_of(root / name))
        for name in files_in(root)
    )
    if not files:
        raise BundleError(f"there is nothing in {root}")
    manifest = root / MANIFEST
    manifest.write_text(BundleManifest(files=files).model_dump_json(indent=1), encoding="utf-8", newline="\n")
    sealed = stamp.model_copy(update={"manifest_sha256": sha256_of(manifest)})
    (root / BUILD_STAMP).write_text(sealed.model_dump_json(indent=1), encoding="utf-8", newline="\n")
    return sealed


def read_sealed(root: Path) -> tuple[BuildStamp, BundleManifest]:
    """The stamp and the manifest of ``root``. ``BundleError`` when one is missing, damaged or not the other's."""
    try:
        stamp = BuildStamp.model_validate_json((root / BUILD_STAMP).read_bytes())
        listed = (root / MANIFEST).read_bytes()
        manifest = BundleManifest.model_validate_json(listed)
    except OSError as exc:
        raise BundleError(f"the folder is no bundle ({type(exc).__name__})") from None
    except ValidationError as exc:
        raise BundleError(f"the bundle's {exc.title} cannot be read") from None
    if hashlib.sha256(listed).hexdigest() != stamp.manifest_sha256:
        raise BundleError(f"{MANIFEST} is not the one the build stamp names")
    return stamp, manifest


def problems(root: Path, only: tuple[str, ...] = ()) -> tuple[str, ...]:
    """What is wrong with the bundle in ``root``, a line for each file; nothing when it is as it was built.

    It finds a copy that went wrong or was meddled with by accident. It is no protection from somebody who
    can write to the folder: they can write a new manifest too. ``only``: just the files whose names begin so.
    """
    try:
        _, manifest = read_sealed(root)
        there = files_in(root)
    except BundleError as exc:
        return (str(exc),)
    except OSError as exc:
        return (f"the folder cannot be read ({type(exc).__name__})",)
    wanted = [file for file in manifest.files if file.path.startswith(only)] if only else manifest.files
    found = [problem for file in wanted if (problem := _problem_of(root, file))]
    listed = {file.path.casefold() for file in manifest.files}  # as Windows compares names
    found.extend(f"{name}: is not in the manifest" for name in there if name.casefold() not in listed)
    if len(found) > SHOWN_PROBLEMS:
        return (*found[:SHOWN_PROBLEMS], f"and {len(found) - SHOWN_PROBLEMS} more")
    return tuple(found)


def _leads_out(root: Path, name: str) -> bool:
    """True for a name that is no plain relative one, and for one that is led elsewhere by a link."""
    parts = PurePosixPath(name).parts
    if "\\" in name or ":" in name or "\0" in name or name.startswith("/") or ".." in parts or not parts:
        return True
    place, home = root.joinpath(*parts).resolve(), root.resolve()  # through every link on the way
    return str(place).casefold() != str(home.joinpath(*parts)).casefold()


def _problem_of(root: Path, file: BundleFile) -> str:
    """Why ``file`` is not as it was built; empty when it is."""
    path = root / PurePosixPath(file.path)
    try:
        if _leads_out(root, file.path):
            return f"{file.path!r}: leads outside the bundle"
        if not path.is_file():
            return f"{file.path}: is missing"
        size = path.stat().st_size
        if size != file.size:
            return f"{file.path}: has {size} bytes, not {file.size}"
        return "" if sha256_of(path) == file.sha256 else f"{file.path}: has been changed"
    except OSError as exc:
        return f"{file.path}: cannot be read ({type(exc).__name__})"
