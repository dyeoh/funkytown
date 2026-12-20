"""Live check of R4 captcha: the captcha reader on this machine, through the legacy code and through maple_solver.

Needs no game window and sends no input. Run it on a test VM from the bot's folder, with the
bot's Python, either way:

    $env:MAPLE_LIVE = '1'; uv run pytest -m live tests/live/solver -p no:xdist -s
    .venv\\Scripts\\python.exe -m tests.live.solver.captcha_check

It loads the captcha reader twice, once by the frozen legacy code
(``tests/parity/legacy_captcha_reference``) and once by the bot's adapter
(``src/detection/captcha_solver.py``) over ``maple_solver``, through ``assets/models.toml``
(which checks each network file's size and sha256 first), each with its load time and the
process's private memory after it. Then every run of ``tests/parity/captcha_cases`` (the four
recorded strip runs whole, in parts and changed) is read by both: the same log-probabilities,
vote and answer with the names, and the bot's ``ClipReader.read`` gives the same ``Reading``
and prints the same lines. Reads alternate which side goes first; the first read of each side
is left out of the timings. The name search runs with its real time limit (3 s) in the timed
reads, so a search that runs out of time on this machine shows up as a difference.

It writes ``logs/live-solver-captcha-<time>/summary.json`` with the numbers for the pull
request and prints it. ``differences`` must be empty. The run keeps one core busy for about
two minutes. Each reader adds about 400 MB of private memory once loaded (most likely
OpenCV's buffers for a 70-frame batch; legacy the same, development PC 2026-12-20).

Files it needs besides the bot's own: ``tests/__init__.py``, ``tests/live/__init__.py``,
``tests/live/solver/``, ``tests/parity/__init__.py``, ``tests/parity/captcha_cases.py``,
``tests/parity/legacy_captcha_reference.py`` and ``tests/fixtures/lie_detector/*_strips.npz``.
"""

from __future__ import annotations

import contextlib
import ctypes
import io
import json
import platform
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
import structlog
from maple_solver.captcha.names import read_name_list
from maple_solver.manifest import read_manifest, sha256_of

from tests.parity import legacy_captcha_reference as legacy
from tests.parity.captcha_cases import differences, readings, recorded_strips

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = ROOT / "assets" / "models.toml"
PERCENTILE_95 = 0.95
MS = 1000.0
READ_FRAMES = 70

MB = 1024.0 * 1024.0


def private_mb() -> float | None:
    """This process's private memory (commit) in MB, on Windows; None elsewhere (as in rune_check)."""
    if sys.platform != "win32":
        return None

    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
            ("PrivateUsage", ctypes.c_size_t),
        ]

    kernel32 = ctypes.windll.kernel32
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.K32GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong]
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    if not kernel32.K32GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        return None
    return round(counters.PrivateUsage / MB, 1)


def _ms(samples: list[float]) -> dict[str, float] | None:
    if not samples:
        return None
    ordered = sorted(samples)
    return {
        "median_ms": round(statistics.median(ordered) * MS, 1),
        "p95_ms": round(ordered[min(len(ordered) - 1, int(len(ordered) * PERCENTILE_95))] * MS, 1),
        "max_ms": round(ordered[-1] * MS, 1),
    }


def _timed(function):
    started = time.perf_counter()
    result = function()
    return result, time.perf_counter() - started


def _drop(*_args):
    """maple_solver's own log events: printed after legacy's lines in the bot, left out of the comparison."""
    raise structlog.DropEvent


def load_both() -> dict:
    """Both readers, with load times, the lines each printed and memory; the files' hashes timed on their own."""
    from src.detection import captcha_solver as adapter

    manifest = read_manifest(MANIFEST)
    entries = [entry for entry in manifest.models if entry.model_id.startswith("captcha_")]
    memory_before = private_mb()
    with contextlib.redirect_stdout(io.StringIO()) as legacy_lines:
        legacy_reader, legacy_s = _timed(legacy.ClipReader)
    memory_legacy = private_mb()
    digests, hash_s = _timed(lambda: [sha256_of(entry.file) == entry.sha256 for entry in entries])
    with contextlib.redirect_stdout(io.StringIO()) as new_lines:
        bot_reader, new_s = _timed(adapter.ClipReader)
    memory_new = private_mb()
    return {
        "legacy_reader": legacy_reader,
        "bot_reader": bot_reader,
        "numbers": {
            "legacy_available": legacy_reader.available,
            "legacy_printed": legacy_lines.getvalue().strip(),
            "new_available": bot_reader.available,
            "new_printed": new_lines.getvalue().strip(),
            "network_files": len(entries),
            "sha256_matches_manifest": bool(entries) and all(digests),
            "legacy_load_s": round(legacy_s, 2),
            "new_load_s": round(new_s, 2),
            "new_hash_s": round(hash_s, 2),
            "private_mb_before": memory_before,
            "private_mb_after_legacy_load": memory_legacy,
            "private_mb_after_new_load": memory_new,
        },
    }


def compare_runs(legacy_reader, bot_reader) -> dict:
    """Every run through both, number for number; the recorded runs' answers against the game's."""
    names = read_name_list(ROOT / "assets" / "detection" / "lie_detector" / "captcha_clip" / "names.txt")
    found = []
    runs = readings()
    for name, run in runs.items():
        found += differences(name, legacy_reader, bot_reader._reader, names, run)
    wrong = []
    for name, (strips, label) in recorded_strips().items():
        reading = bot_reader.read(strips[:READ_FRAMES])
        if reading.answer != label or reading.listed != label:
            wrong.append(f"{name}: {reading.answer!r} / {reading.listed!r}, the game took {label!r}")
    return {"runs": len(runs), "differences": found, "recorded_answers_wrong": wrong}


def time_reads(legacy_reader, bot_reader) -> dict:
    """ClipReader.read of both, on every run: the same Reading and lines, and the read times."""
    found, times = [], {"legacy": [], "new": []}
    for number, (name, run) in enumerate(readings().items()):
        sides = [("legacy", legacy_reader), ("new", bot_reader)]
        if number % 2:
            sides.reverse()
        outcomes = {}
        for side, reader in sides:
            with contextlib.redirect_stdout(io.StringIO()) as printed:
                reading, elapsed = _timed(lambda reader=reader, run=run: reader.read(run))
            outcomes[side] = (tuple(reading), printed.getvalue())
            if number > 0 and len(run) >= READ_FRAMES:
                times[side].append(elapsed)
        if outcomes["legacy"] != outcomes["new"]:
            found.append(f"{name}: {outcomes['legacy']} / {outcomes['new']}")
    return {"differences": found, "legacy_read_70": _ms(times["legacy"]), "new_read_70": _ms(times["new"])}


def run_check() -> dict:
    """The whole check; the summary is written to logs/ and returned."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    saved_logging = structlog.get_config()
    structlog.configure(processors=[_drop], cache_logger_on_first_use=False)
    try:
        loaded = load_both()
        summary = {
            "machine": platform.node(),
            "python": platform.python_version(),
            "opencv": cv2.__version__,
            "numpy": np.__version__,
            "load": loaded["numbers"],
        }
        if loaded["legacy_reader"].available and loaded["bot_reader"].available:
            summary["runs"] = compare_runs(loaded["legacy_reader"], loaded["bot_reader"])
            summary["reads"] = time_reads(loaded["legacy_reader"], loaded["bot_reader"])
    finally:
        structlog.configure(**saved_logging)
    summary["differences"] = summary.get("runs", {}).get("differences", []) + summary.get("reads", {}).get(
        "differences", []
    )
    folder = ROOT / "logs" / f"live-solver-captcha-{stamp}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> int:
    """Run the check, print the summary; exit code 0 only when both loaded and nothing differs."""
    summary = run_check()
    print(json.dumps(summary, indent=2))
    ok = summary["load"]["new_available"] and "runs" in summary and not summary["differences"]
    return 0 if ok and not summary["runs"]["recorded_answers_wrong"] else 1


if __name__ == "__main__":
    sys.exit(main())
