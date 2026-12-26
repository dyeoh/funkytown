"""What is in a bundle, and whether it is all still there and unchanged.

``bundle_manifest.json`` lists every file with its size and SHA-256. The build stamp beside it holds
the SHA-256 of that list, so the stamp an agent reports names the exact files it was made of.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

from maple_contracts.common import BuildStamp
from maple_core.errors import MapleError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..api.version import BUILD_STAMP

MANIFEST = "bundle_manifest.json"
UNLISTED = frozenset({MANIFEST, BUILD_STAMP})  # neither can hold its own hash
CODE_FOLDERS = ("python/", "assets/")  # a file too many in these could be loaded in place of the right one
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


def files_in(root: Path) -> Iterator[str]:
    """Every file of the bundle that the manifest is to list, in order."""
    names = (path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())
    return iter(sorted(name for name in names if name not in UNLISTED))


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
        raise BundleError(f"{root} is no bundle: {Path(exc.filename or '').name}: {type(exc).__name__}") from None
    except ValidationError as exc:
        raise BundleError(f"the bundle's {exc.title} cannot be read") from None
    if hashlib.sha256(listed).hexdigest() != stamp.manifest_sha256:
        raise BundleError(f"{MANIFEST} is not the one the build stamp names")
    return stamp, manifest


def problems(root: Path) -> tuple[str, ...]:
    """What is wrong with the bundle in ``root``, a line for each file; nothing when it is as it was built."""
    try:
        _, manifest = read_sealed(root)
    except BundleError as exc:
        return (str(exc),)
    found = [problem for file in manifest.files if (problem := _problem_of(root, file))]
    listed = {file.path for file in manifest.files}
    extra = (name for name in files_in(root) if name.startswith(CODE_FOLDERS) and name not in listed)
    found.extend(f"{name}: is not in the manifest" for name in extra)
    if len(found) > SHOWN_PROBLEMS:
        return (*found[:SHOWN_PROBLEMS], f"and {len(found) - SHOWN_PROBLEMS} more")
    return tuple(found)


def _problem_of(root: Path, file: BundleFile) -> str:
    """Why ``file`` is not as it was built; empty when it is."""
    inside = PurePosixPath(file.path)
    if inside.is_absolute() or ".." in inside.parts:
        return f"{file.path}: is outside the bundle"
    path = root / inside
    try:
        if not path.is_file():
            return f"{file.path}: is missing"
        size = path.stat().st_size
        if size != file.size:
            return f"{file.path}: has {size} bytes, not {file.size}"
        return "" if sha256_of(path) == file.sha256 else f"{file.path}: has been changed"
    except OSError as exc:
        return f"{file.path}: cannot be read ({type(exc).__name__})"
