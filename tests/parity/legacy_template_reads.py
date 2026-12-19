"""Every image the legacy bot reads when its modules are imported, recorded in a fresh process.

Run by ``test_template_registry_parity.py`` as::

    python -m tests.parity.legacy_template_reads <out.json>

from the repository root, the folder the bot runs in. It turns the asset registry off (so
every read reaches ``cv2.imread``), wraps ``cv2.imread``, imports every module under ``src/``
and ``resources/command_books/``, and writes one record per read: the file, the flag, the
function that called ``cv2.imread``, the frames above it, and for ``load_template`` the
arguments it was given. Reads made later (on a first use, not at import) are not seen here;
the parity test finds them in the source instead.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ("src", "resources/command_books")
CALLERS_KEPT = 3  # frames recorded above the reader
LOADER = "load_template"


def legacy_modules(root: Path = ROOT) -> list[str]:
    """The dotted names of every legacy module under ``SOURCES``, in a fixed order."""
    names = []
    for source in SOURCES:
        for path in sorted((root / source).rglob("*.py")):
            parts = path.relative_to(root).with_suffix("").parts
            if parts[-1] == "__init__":
                continue
            names.append(".".join(parts))
    return names


def where(frame) -> str:
    """``file:function`` of a frame, the file relative to the repository when it lies in it."""
    return f"{relative(frame.f_code.co_filename)}:{frame.f_code.co_name}"


def relative(path) -> str:
    absolute = os.path.normpath(os.path.abspath(str(path)))
    try:
        return Path(absolute).relative_to(ROOT).as_posix()
    except ValueError:
        return Path(absolute).as_posix()


def plain(value):
    """``value`` if JSON can hold it as it is, else its repr."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    return repr(value)


def describe(frame, path, flags: int) -> dict:
    record = {"file": relative(path), "flags": int(flags), "reader": where(frame), "callers": []}
    caller = frame.f_back
    while caller is not None and len(record["callers"]) < CALLERS_KEPT:
        record["callers"].append(where(caller))
        caller = caller.f_back
    if frame.f_code.co_name == LOADER:
        arguments = frame.f_locals
        record["args"] = {name: plain(arguments.get(name)) for name in ("filename", "grayscale", "quiet")}
        base_dir = arguments.get("base_dir")
        record["args"]["base_dir"] = relative(base_dir) if base_dir else plain(base_dir)
    return record


def record(out: Path) -> None:
    """Import every legacy module with ``cv2.imread`` watched; write the reads and the failed imports."""
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    import cv2
    from maple_vision.assets.registry import AssetRegistry

    def no_registry(cls, assets_dir):
        raise OSError("the registry is off while legacy reads are recorded")

    AssetRegistry.from_dir = classmethod(no_registry)
    original = cv2.imread
    reads: list[dict] = []

    def watched(path, flags=cv2.IMREAD_COLOR):
        reads.append(describe(sys._getframe(1), path, flags))
        return original(path, flags)

    cv2.imread = watched
    failed = {}
    for name in legacy_modules():
        try:
            importlib.import_module(name)
        except Exception as error:  # noqa: BLE001 (a module that cannot be imported here is reported)
            failed[name] = f"{type(error).__name__}: {error}"
    out.write_text(json.dumps({"reads": reads, "failed": failed}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    record(Path(sys.argv[1]))
