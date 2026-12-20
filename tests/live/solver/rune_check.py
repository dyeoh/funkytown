"""Live check of R4 rune: the rune model on this machine, through the legacy code and through maple_solver.

Needs no game window and sends no input. Run it on a test VM from the bot's folder, with the
bot's Python, either way:

    $env:MAPLE_LIVE = '1'; uv run pytest -m live tests/live/solver -p no:xdist -s
    .venv\\Scripts\\python.exe -m tests.live.solver.rune_check

It loads the rune model twice, once by the frozen legacy code (``tests/parity/legacy_rune_reference``)
and once by ``maple_solver`` through ``assets/models.toml`` (which checks the file's size and sha256
first), each with its load time and the process's private memory after it. Then every saved rune
picture (``tests/fixtures/rune`` and ``src/modules/docs/rune_screenshots``) is read by both: the same
raw outputs, boxes, scores, arrows and directions, and the eight service crops give PyTorch's answers.
Last, ``solve_rune()`` in local mode through the legacy solver and through the adapter
(``src/modules/rune_solver.py``) on each service crop placed in the rune area of a frame: the same
directions and the same printed lines. Reads alternate which side goes first; the first read of
each side is left out of the timings.

It writes ``logs/live-solver-rune-<time>/summary.json`` with the numbers for the pull request and
prints it. ``differences`` must be empty. The run keeps one core busy for about a minute and needs
about 1 GB of memory while both models are loaded.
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
from types import SimpleNamespace

import cv2
import numpy as np
import structlog
from maple_core.timing import Deadline
from maple_solver.loading import ModelSlot
from maple_solver.manifest import NoModel, read_manifest, sha256_of
from maple_solver.rune.network import RUNE_MODEL_ID, load_rune_network
from maple_solver.rune.solver import RuneSolver

from tests.parity import legacy_rune_reference as legacy
from tests.parity.rune_cases import FIXTURES, FRAME_SHAPE, RUNE_AREA, differences, saved_pictures

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = ROOT / "assets" / "models.toml"
LOAD_WAIT_S = 600.0
PERCENTILE_95 = 0.95
MS = 1000.0
MB = 1024.0 * 1024.0
LETTERS = {"u": "up", "d": "down", "l": "left", "r": "right"}


def private_mb() -> float | None:
    """This process's private memory (commit) in MB, on Windows; None elsewhere."""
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


def load_both() -> dict:
    """Both models, with load times and memory; the new one's file hash timed on its own too."""
    entry = read_manifest(MANIFEST).entry(RUNE_MODEL_ID)
    memory_before = private_mb()
    with contextlib.redirect_stdout(io.StringIO()) as legacy_lines:
        legacy_model, legacy_s = _timed(legacy.RuneModel)
    memory_legacy = private_mb()
    digest, hash_s = _timed(lambda: sha256_of(entry.file))
    slot = ModelSlot(RUNE_MODEL_ID, lambda: load_rune_network(MANIFEST))
    network, new_s = _timed(lambda: slot.get(Deadline.after(LOAD_WAIT_S)))
    memory_new = private_mb()
    return {
        "legacy_model": legacy_model,
        "network": network,
        "numbers": {
            "legacy_available": legacy_model.available,
            "legacy_problem": legacy_model.problem,
            "legacy_printed": legacy_lines.getvalue().strip(),
            "new_available": not isinstance(network, NoModel),
            "new_problem": network.detail if isinstance(network, NoModel) else "",
            "sha256_matches_manifest": digest == entry.sha256,
            "legacy_load_s": round(legacy_s, 2),
            "new_load_s": round(new_s, 2),
            "new_hash_s": round(hash_s, 2),
            "private_mb_before": memory_before,
            "private_mb_after_legacy_load": memory_legacy,
            "private_mb_after_new_load": memory_new,
        },
    }


def compare_pictures(legacy_model, network) -> dict:
    """Every saved picture through both: differences, PyTorch's answers, read times."""
    pictures = saved_pictures()
    answers = json.loads((FIXTURES / "answers.json").read_text(encoding="utf-8"))
    found, times = [], {"legacy": [], "new": []}
    for number, (name, picture) in enumerate(pictures.items()):
        sides = [("legacy", legacy_model.read), ("new", network.read)]
        if number % 2:
            sides.reverse()
        for side, read in sides:
            _directions, elapsed = _timed(lambda read=read: read(picture))
            if number > 0:
                times[side].append(elapsed)
        found += differences(name, legacy_model, network, picture)
    wrong = [
        name
        for name, answer in answers.items()
        if network.read(pictures[f"rune/{name}"]) != [LETTERS[letter] for letter in answer]
    ]
    return {
        "pictures": len(pictures),
        "differences": found,
        "pytorch_answers_wrong": wrong,
        "legacy_read": _ms(times["legacy"]),
        "new_read": _ms(times["new"]),
    }


def compare_solve_rune(legacy_model, network) -> dict:
    """solve_rune() in local mode through the legacy solver and the adapter, on each service crop."""
    from src.common import config
    from src.modules import rune_solver as adapter

    gui = SimpleNamespace(settings=SimpleNamespace(auto=SimpleNamespace(auto_change_settings={"Rune Solver Mode": "local"})))
    saved = (legacy._model, legacy.config.gui, legacy.config.capture, adapter._solver)
    saved_logging = structlog.get_config()
    structlog.configure(processors=[_drop], cache_logger_on_first_use=False)  # only legacy's lines are compared
    saved_config = (getattr(config, "gui", None), getattr(config, "capture", None))
    legacy._model, legacy.config.gui, config.gui = legacy_model, gui, gui
    adapter._solver = RuneSolver(ModelSlot(RUNE_MODEL_ID, lambda: network), adapter._make_solver().api)
    found, times = [], {"legacy": [], "new": []}
    try:
        for number, path in enumerate(sorted(FIXTURES.glob("*.png"))):
            frame = np.zeros(FRAME_SHAPE, np.uint8)
            frame[RUNE_AREA] = cv2.imread(str(path))
            capture = SimpleNamespace(frame=frame)
            legacy.config.capture, config.capture = capture, capture
            outcomes = {}
            for side, module in (("legacy", legacy), ("new", adapter)):
                with contextlib.redirect_stdout(io.StringIO()) as printed:
                    directions, elapsed = _timed(module.solve_rune)
                outcomes[side] = (directions, printed.getvalue())
                if number > 0:
                    times[side].append(elapsed)
            if outcomes["legacy"] != outcomes["new"]:
                found.append(f"{path.name}: {outcomes['legacy']} / {outcomes['new']}")
    finally:
        legacy._model, legacy.config.gui, legacy.config.capture, adapter._solver = saved
        config.gui, config.capture = saved_config
        structlog.configure(**saved_logging)
    return {"crops": len(list(FIXTURES.glob("*.png"))), "differences": found,
            "legacy_solve": _ms(times["legacy"]), "new_solve": _ms(times["new"])}


def _drop(*_args):
    """maple_solver's own log events: printed after legacy's lines in the bot, left out of the comparison."""
    raise structlog.DropEvent


def run_check() -> dict:
    """The whole check; the summary is written to logs/ and returned."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    loaded = load_both()
    summary = {
        "machine": platform.node(),
        "python": platform.python_version(),
        "opencv": cv2.__version__,
        "numpy": np.__version__,
        "load": loaded["numbers"],
    }
    if loaded["legacy_model"].available and not isinstance(loaded["network"], NoModel):
        summary["pictures"] = compare_pictures(loaded["legacy_model"], loaded["network"])
        summary["solve_rune"] = compare_solve_rune(loaded["legacy_model"], loaded["network"])
    summary["differences"] = summary.get("pictures", {}).get("differences", []) + summary.get(
        "solve_rune", {}
    ).get("differences", [])
    folder = ROOT / "logs" / f"live-solver-rune-{stamp}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> int:
    """Run the check, print the summary; exit code 0 only when both loaded and nothing differs."""
    summary = run_check()
    print(json.dumps(summary, indent=2))
    ok = summary["load"]["new_available"] and "pictures" in summary and not summary["differences"]
    return 0 if ok and not summary["pictures"]["pytorch_answers_wrong"] else 1


if __name__ == "__main__":
    sys.exit(main())
