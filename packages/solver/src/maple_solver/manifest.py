"""The model manifest (ADR-0008): which model files the solvers load, and what is known about each.

The manifest is a TOML file (``assets/models.toml`` in this repository). Each ``[[model]]`` names one
file, relative to the manifest's folder, with its size and sha256, the commit of the research repository
that produced it, and its evaluation numbers. The word ``unknown`` marks what nobody recorded.

A loader calls ``check_file`` before it hands the file to a runtime. A file that is missing, is a Git LFS
pointer, or differs in size or sha256 from the manifest raises ``ModelError``: the solver then has no
model, with the reason, and never crashes.
"""

from __future__ import annotations

import hashlib
import tomllib
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, TypeGuard

UNKNOWN = "unknown"
SCHEMA_VERSION = 1
LFS_POINTER_HEAD = b"version https://git-lfs"
HASH_CHUNK_BYTES = 1 << 20


class ModelFault(StrEnum):
    """Why there is no model."""

    MANIFEST = "manifest"  # the manifest is missing or unreadable, or does not list the model
    MISSING = "missing"  # the model file is not there
    LFS_POINTER = "lfs_pointer"  # the checkout holds Git LFS's small pointer in place of the file
    WRONG_FILE = "wrong_file"  # size or sha256 differ from the manifest
    SETTINGS = "settings"  # the model's own settings file is missing or wrong
    UNREADABLE = "unreadable"  # the runtime cannot read the file, or its outputs do not fit
    LOADING = "loading"  # still loading when the caller stopped waiting


class ModelError(Exception):
    """A model cannot be used; ``fault`` says what kind of problem, the message says what exactly."""

    def __init__(self, fault: ModelFault, detail: str) -> None:
        super().__init__(detail)
        self.fault = fault


@dataclass(frozen=True)
class NoModel:
    """The answer of a loader when there is no model: which one, and why."""

    model_id: str
    fault: ModelFault
    detail: str


@dataclass(frozen=True)
class Evaluation:
    """One number measured on a model, with what it was measured on and where the number comes from."""

    metric: str
    value: float
    dataset: str
    source: str
    out_of: float | None = None
    unit: str = ""


@dataclass(frozen=True)
class ModelEntry:
    """One model of the manifest. ``file`` and ``settings`` are absolute paths."""

    model_id: str
    file: Path
    sha256: str
    size_bytes: int
    settings: Path | None
    research_commit: str
    added_in: str
    evaluations: tuple[Evaluation, ...]
    notes: str = ""

    @property
    def research_commit_known(self) -> bool:
        """True when the manifest names the research commit that produced the file."""
        return self.research_commit != UNKNOWN


@dataclass(frozen=True)
class ModelManifest:
    """Every model of one manifest file."""

    path: Path
    models: tuple[ModelEntry, ...]

    def entry(self, model_id: str) -> ModelEntry:
        """The entry of ``model_id``; ``ModelError`` when the manifest does not list it."""
        for model in self.models:
            if model.model_id == model_id:
                return model
        raise ModelError(ModelFault.MANIFEST, f"{self.path.name} lists no model '{model_id}'")


def read_manifest(path: Path) -> ModelManifest:
    """The manifest at ``path``; ``ModelError`` (fault ``MANIFEST``) when it is missing or wrong."""
    if not path.is_file():
        raise ModelError(ModelFault.MANIFEST, f"{path.name} is missing")
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ModelError(ModelFault.MANIFEST, f"{path.name}: {error}") from error
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ModelError(ModelFault.MANIFEST, f"{path.name}: schema_version is not {SCHEMA_VERSION}")
    tables = _table_list(data, "model", path.name)
    return ModelManifest(path, tuple(_entry(table, path) for table in tables))


def check_file(entry: ModelEntry) -> None:
    """Raise ``ModelError`` unless ``entry.file`` is there and is the file the manifest describes.

    The checks go from cheap to dear: present, not a Git LFS pointer, the size, then the sha256.
    """
    name = entry.file.name
    if not entry.file.is_file():
        raise ModelError(ModelFault.MISSING, f"model file {name} is missing")
    with entry.file.open("rb") as handle:
        head = handle.read(len(LFS_POINTER_HEAD))
    if head == LFS_POINTER_HEAD:
        raise ModelError(ModelFault.LFS_POINTER, f"model file {name} is a Git LFS pointer (run 'git lfs pull')")
    size = entry.file.stat().st_size
    if size != entry.size_bytes:
        wrong = f"model file {name} has {size} bytes, the manifest says {entry.size_bytes}"
        raise ModelError(ModelFault.WRONG_FILE, wrong)
    digest = sha256_of(entry.file)
    if digest != entry.sha256:
        wrong = f"model file {name} has sha256 {digest}, the manifest says {entry.sha256}"
        raise ModelError(ModelFault.WRONG_FILE, wrong)


def sha256_of(path: Path) -> str:
    """The sha256 of the file at ``path`` in hex, read in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def _entry(table: dict[str, Any], manifest: Path) -> ModelEntry:
    where = f"{manifest.name} [[model]]"
    settings = table.get("settings")
    if settings is not None and not isinstance(settings, str):
        raise ModelError(ModelFault.MANIFEST, f"{where}: settings must be a path")
    return ModelEntry(
        model_id=_text(table, "id", where),
        file=_inside(manifest.parent, _text(table, "file", where), "file", where),
        sha256=_text(table, "sha256", where).lower(),
        size_bytes=_whole(table, "size_bytes", where),
        settings=None if settings is None else _inside(manifest.parent, settings, "settings", where),
        research_commit=_text(table, "research_commit", where),
        added_in=_text(table, "added_in", where),
        evaluations=tuple(_evaluation(item, where) for item in _table_list(table, "evaluation", where)),
        notes=str(table.get("notes", "")),
    )


def _evaluation(table: dict[str, Any], where: str) -> Evaluation:
    here = f"{where} [[evaluation]]"
    out_of = table.get("out_of")
    if out_of is not None and not _is_number(out_of):
        raise ModelError(ModelFault.MANIFEST, f"{here}: out_of must be a number")
    return Evaluation(
        metric=_text(table, "metric", here),
        value=_number(table, "value", here),
        dataset=_text(table, "dataset", here),
        source=_text(table, "source", here),
        out_of=None if out_of is None else float(out_of),
        unit=str(table.get("unit", "")),
    )


def _table_list(data: dict[str, Any], key: str, where: str) -> list[dict[str, Any]]:
    tables = data.get(key, [])
    if not isinstance(tables, list) or not all(isinstance(table, dict) for table in tables):  # pyright: ignore[reportUnknownVariableType]
        raise ModelError(ModelFault.MANIFEST, f"{where}: {key} must be a list of tables")
    return tables  # pyright: ignore[reportUnknownVariableType]


def _inside(folder: Path, name: str, key: str, where: str) -> Path:
    """``folder / name``; ``ModelError`` when that path leaves the manifest's folder (absolute, or through ``..``)."""
    path = folder / name
    if not path.resolve().is_relative_to(folder.resolve()):
        raise ModelError(ModelFault.MANIFEST, f"{where}: {key} must be a path inside {folder.name}")
    return path


def _text(table: dict[str, Any], key: str, where: str) -> str:
    value = table.get(key)
    if not isinstance(value, str) or not value:
        raise ModelError(ModelFault.MANIFEST, f"{where}: {key} must be a non-empty string")
    return value


def _whole(table: dict[str, Any], key: str, where: str) -> int:
    value = table.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ModelError(ModelFault.MANIFEST, f"{where}: {key} must be a whole number")
    return value


def _number(table: dict[str, Any], key: str, where: str) -> float:
    value = table.get(key)
    if not _is_number(value):
        raise ModelError(ModelFault.MANIFEST, f"{where}: {key} must be a number")
    return float(value)


def _is_number(value: object) -> TypeGuard[int | float]:
    return isinstance(value, int | float) and not isinstance(value, bool)
