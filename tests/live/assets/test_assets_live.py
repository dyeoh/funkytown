"""Live check of R3, second part: the asset registry on a game machine's own files.

Run on a test VM, from the bundle or checkout of this branch. It needs no game window and
sends no input; it reads the files the bot would load:

    $env:MAPLE_LIVE = '1'; uv run pytest -m live tests/live/assets -p no:xdist -s

It checks every entry of ``assets/manifest.json`` against the file on this machine, runs the
legacy start-up check (``templates.game_asset_problems``), loads each game sprite legacy
uses through the frozen legacy loader and through the adapter (arrays, flags and printed
lines compared), and times the start-up load of those sprites both ways (the adapter's
time includes reading the manifest). The two sides take turns, and the side that goes
first alternates, so neither gains from the other having just read the files.

It writes ``logs/live-assets-<time>/summary.json`` with the numbers for the pull request:
entries checked, the problems found (only the known missing file is expected), the
start-up check's lines (must be none), differences between the two loaders (must be 0)
and the load times (median and worst, ms).
"""

from __future__ import annotations

import json
import os
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from maple_vision.assets.registry import AssetError, AssetFault, AssetRegistry
from src.common import templates

from tests.parity import legacy_assets_reference as legacy
from tests.parity.test_asset_registry_parity import KNOWN_MISSING, assert_same_image

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("MAPLE_LIVE") != "1", reason="needs a game machine: set MAPLE_LIVE=1"),
]

ROOT = Path(__file__).resolve().parents[3]
ASSETS = ROOT / "assets"
ROUNDS = 50  # start-up loads timed per side
MS = 1000.0


def differs(capsys, asset_id) -> bool:
    """True if the adapter and legacy give arrays a caller could tell apart, or print differently."""
    capsys.readouterr()
    old = legacy.load_game_asset(str(ASSETS), asset_id)
    old_out = capsys.readouterr().out
    new = templates.load_game_asset(asset_id)
    new_out = capsys.readouterr().out
    try:
        assert_same_image(new, old)
    except AssertionError:
        return True
    return new_out != old_out


def time_loads() -> tuple[list[float], list[float]]:
    """Milliseconds per start-up load of every sprite legacy uses, legacy and adapter, ``ROUNDS`` each."""
    ids = templates.PINNED_GAME_ASSETS + templates.UNPINNED_GAME_ASSETS
    times: dict[str, list[float]] = {"legacy": [], "adapter": []}
    sides = {"legacy": legacy_loads, "adapter": adapter_loads}
    for round_index in range(ROUNDS):
        order = ("legacy", "adapter") if round_index % 2 == 0 else ("adapter", "legacy")
        for side in order:
            start = time.perf_counter()
            sides[side](ids)
            times[side].append((time.perf_counter() - start) * MS)
    return times["legacy"], times["adapter"]


def legacy_loads(ids) -> None:
    for asset_id in ids:
        legacy.load_game_asset(str(ASSETS), asset_id, quiet=True)


def adapter_loads(ids) -> None:
    templates._REGISTRIES.clear()  # noqa: SLF001 (the manifest is read at start-up: time it too)
    for asset_id in ids:
        templates.load_game_asset(asset_id, quiet=True)


def summary_of(times: list[float]) -> dict[str, float]:
    return {"median_ms": round(statistics.median(times), 3), "worst_ms": round(max(times), 3)}


def test_the_registry_on_this_machines_files(capsys, monkeypatch):
    monkeypatch.setattr(templates, "ASSETS_DIR", str(ASSETS))
    templates._REGISTRIES.clear()  # noqa: SLF001 (start from this machine's manifest)
    registry = AssetRegistry.from_dir(ASSETS)
    manifest = json.loads((ASSETS / "manifest.json").read_text(encoding="utf-8"))
    ids = [entry["id"] for entry in manifest["entries"]]
    problems: list[str] = []
    faults: list[tuple[str, AssetFault]] = []
    try:
        registry.require(ids)
    except AssetError as error:
        problems = [str(problem) for problem in error.problems]
        faults = [(problem.asset_id, problem.fault) for problem in error.problems]

    start_up = templates.game_asset_problems()
    ids_used = templates.PINNED_GAME_ASSETS + templates.UNPINNED_GAME_ASSETS
    differences = [asset_id for asset_id in ids_used if differs(capsys, asset_id)]

    old_times, new_times = time_loads()
    out = ROOT / "logs" / f"live-assets-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}"
    out.mkdir(parents=True, exist_ok=True)
    summary = {
        "entries_checked": len(ids),
        "problems": problems,
        "start_up_check": start_up,
        "sprites_compared": len(templates.PINNED_GAME_ASSETS) + len(templates.UNPINNED_GAME_ASSETS),
        "differences": differences,
        "legacy_load": summary_of(old_times),
        "adapter_load": summary_of(new_times),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    with capsys.disabled():
        print(json.dumps(summary, indent=2))  # noqa: T201 (the numbers for the pull request)

    assert differences == []
    assert start_up == []
    assert faults == [(asset_id, AssetFault.MISSING) for asset_id in KNOWN_MISSING]
