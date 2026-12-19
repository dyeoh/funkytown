"""Live check of R3, second part: the asset registry on a game machine's own files.

Run on a test VM, from the bundle or checkout of this branch. It needs no game window and
sends no input; it reads the files the bot would load:

    $env:MAPLE_LIVE = '1'; uv run pytest -m live tests/live/assets -p no:xdist -s

It checks every entry of ``assets/manifest.json`` against the file on this machine, runs the
legacy start-up check (``templates.asset_problems``: game sprites and screenshot templates),
loads each game sprite legacy uses, and every picture under ``assets/`` and
``src/login/assets`` in grayscale and in colour as ``load_template`` would, through the
frozen legacy loaders and through the adapter (arrays, flags and printed lines compared),
and times the start-up load of the sprites and of the pinned templates both ways (the
adapter's time includes reading the manifest). The two sides take turns, and the side that
goes first alternates, so neither gains from the other having just read the files. It also
times the start-up check itself, which reads the manifest and checks every pinned sprite
and template.

It writes ``logs/live-assets-<time>/summary.json`` with the numbers for the pull request:
entries checked, the problems found (none are expected), the start-up check's lines (must
be none), differences between the loaders (must be none) and the load times (median and
worst, ms).

2026-12-20: 89 pinned templates (31 before). On the development PC, 30 runs each, the
start-up check took a median of 97.5 ms with 31 and 252.0 ms with 89.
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
from tests.parity import legacy_templates_reference as legacy_templates
from tests.parity.test_asset_registry_parity import KNOWN_MISSING, assert_same_image

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("MAPLE_LIVE") != "1", reason="needs a game machine: set MAPLE_LIVE=1"),
]

ROOT = Path(__file__).resolve().parents[3]
ASSETS = ROOT / "assets"
LOGIN_ASSETS = ROOT / "src" / "login" / "assets"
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


def template_differs(capsys, filename: str, *, grayscale: bool, base_dir: str | None) -> bool:
    """True if load_template and the frozen legacy one give arrays a caller could tell apart, or print differently."""
    capsys.readouterr()
    try:
        old = legacy_templates.load_template(str(ASSETS), filename, grayscale=grayscale, base_dir=base_dir)
        old_out = capsys.readouterr().out
        new = templates.load_template(filename, grayscale=grayscale, base_dir=base_dir)
        new_out = capsys.readouterr().out
        assert_same_image(new, old)
    except Exception:  # noqa: BLE001 (a load that raises is a difference to record, not a reason to lose the run)
        return True
    return new_out != old_out


def template_loads() -> list[tuple[str, str | None]]:
    """Every picture as load_template is asked for it: by name under assets/, or by name in src/login/assets."""
    loads: list[tuple[str, str | None]] = []
    for path in sorted(ASSETS.rglob("*")):
        if path.suffix.lower() in (".png", ".jpg"):
            loads.append((path.relative_to(ASSETS).as_posix(), None))
    loads += [(path.name, str(LOGIN_ASSETS)) for path in sorted(LOGIN_ASSETS.glob("*.png"))]
    return loads


def time_loads(sides: dict) -> tuple[list[float], list[float]]:
    """Milliseconds per start-up load by each of the two ``sides`` (legacy, adapter), ``ROUNDS`` each."""
    times: dict[str, list[float]] = {"legacy": [], "adapter": []}
    for round_index in range(ROUNDS):
        order = ("legacy", "adapter") if round_index % 2 == 0 else ("adapter", "legacy")
        for side in order:
            start = time.perf_counter()
            sides[side]()
            times[side].append((time.perf_counter() - start) * MS)
    return times["legacy"], times["adapter"]


def legacy_loads() -> None:
    for asset_id in templates.PINNED_GAME_ASSETS + templates.UNPINNED_GAME_ASSETS:
        legacy.load_game_asset(str(ASSETS), asset_id, quiet=True)


def adapter_loads() -> None:
    templates._REGISTRIES.clear()  # noqa: SLF001 (the manifest is read at start-up: time it too)
    for asset_id in templates.PINNED_GAME_ASSETS + templates.UNPINNED_GAME_ASSETS:
        templates.load_game_asset(asset_id, quiet=True)


def legacy_template_loads() -> None:
    for filename in templates.PINNED_TEMPLATES:
        legacy_templates.load_template(str(ASSETS), filename, quiet=True)


def adapter_template_loads() -> None:
    templates._REGISTRIES.clear()  # noqa: SLF001 (the manifest is read at start-up: time it too)
    for filename in templates.PINNED_TEMPLATES:
        templates.load_template(filename, quiet=True)


def start_up_check_times() -> list[float]:
    """Milliseconds per run of the start-up check, the manifest read again each time, ``ROUNDS`` runs.

    It runs after the load timings, so the files are in the system's cache
    already: the time of a check on a warm machine, not of the first start
    after a boot.
    """
    times: list[float] = []
    for _ in range(ROUNDS):
        templates._REGISTRIES.clear()  # noqa: SLF001 (the check reads the manifest at start-up: time it too)
        start = time.perf_counter()
        templates.asset_problems()
        times.append((time.perf_counter() - start) * MS)
    return times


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

    start_up = templates.asset_problems()
    ids_used = templates.PINNED_GAME_ASSETS + templates.UNPINNED_GAME_ASSETS
    differences = [asset_id for asset_id in ids_used if differs(capsys, asset_id)]
    loads = template_loads()
    template_differences = [
        f"{filename} ({'gray' if grayscale else 'colour'})"
        for filename, base_dir in loads
        for grayscale in (True, False)
        if template_differs(capsys, filename, grayscale=grayscale, base_dir=base_dir)
    ]

    old_times, new_times = time_loads({"legacy": legacy_loads, "adapter": adapter_loads})
    old_template_times, new_template_times = time_loads({"legacy": legacy_template_loads, "adapter": adapter_template_loads})
    check_times = start_up_check_times()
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
        "template_loads_compared": 2 * len(loads),
        "pinned_templates": len(templates.PINNED_TEMPLATES),
        "template_differences": template_differences,
        "legacy_template_load": summary_of(old_template_times),
        "adapter_template_load": summary_of(new_template_times),
        "start_up_check_time": summary_of(check_times),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    with capsys.disabled():
        print(json.dumps(summary, indent=2))  # noqa: T201 (the numbers for the pull request)

    assert differences == []
    assert template_differences == []
    assert start_up == []
    assert faults == [(asset_id, AssetFault.MISSING) for asset_id in KNOWN_MISSING]
