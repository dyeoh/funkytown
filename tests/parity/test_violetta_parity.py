"""Parity: the legacy Violetta tracker through ``maple_solver.violetta`` against the legacy code.

The legacy side is ``legacy_violetta_reference``, a frozen verbatim copy of
``src/detection/violetta_fit.py`` and ``src/detection/violetta_tracker.py`` (develop @ 7e2df198).
The new side is ``maple_solver.violetta`` through today's two modules, the adapters over it.

Gate (docs/port-backlog.md, the Violetta rows: "recorded rounds: the same clicks and answers"; "the
two-move shuffles and the recorded single moves: the same mappings"): identical, to the bit and of
the same type, with the same ``[Violetta]`` lines,

* on every Violetta picture of the repository and made ones (``picture_differences``);
* on the 18 recorded shuffles, made ones and the odd ones (``shuffle_differences``);
* over the recorded Maple2 round's figures and made rounds (``script_differences``);
* over every recorded round on the development PC, frame by frame through each side's own network
  (``round_differences``); skipped where the recordings are not (they are outside the repository).

The one difference on purpose: a network file the model manifest does not describe is not used.
"""

from __future__ import annotations

import importlib
from collections import Counter
from pathlib import Path

import cv2
import pytest
from maple_solver.manifest import ModelError, read_manifest

from . import legacy_violetta_reference as legacy
from . import violetta_cases as cases

vf = importlib.import_module("src.detection.violetta_fit")
vt = importlib.import_module("src.detection.violetta_tracker")

PICTURES = cases.window_pictures()
RECORDED = cases.recorded_shuffles()
ODD = cases.odd_shuffles()
ROUNDS = cases.recorded_rounds()
MADE_SHUFFLES = 40
SCRIPT_SEEDS = range(24)
IN_A_ROW = ("violetta_reveal.png", "violetta_shuffle.png", "violetta_answer.png", "violetta_msea_answer_0.png",
            "violetta_msea_answer_1.png", "violetta_msea_answer_2.png")


@pytest.mark.parametrize("name", sorted(PICTURES))
def test_the_same_results_on_each_picture(name):
    assert cases.picture_differences(name, PICTURES[name], legacy) == []


def test_the_same_figures_over_different_crops_in_a_row():
    windows = [PICTURES[name] for name in IN_A_ROW]
    assert cases.sequence_differences(windows, [0.0, 0.04, 0.08, 0.12, 0.5, 0.54], legacy) == []


def test_the_same_peaks_on_made_network_outputs():
    assert cases.decode_differences(legacy, runs=60, seed=3) == []


@pytest.mark.parametrize("name", sorted(RECORDED))
def test_the_same_answer_on_each_recorded_shuffle(name):
    frames, before, after = RECORDED[name]
    assert cases.shuffle_differences(name, frames, legacy) == []
    assert vt.pin_shuffle(frames)[0][before] == after


@pytest.mark.parametrize("name", sorted(ODD))
def test_the_same_answer_on_odd_shuffles(name):
    assert cases.shuffle_differences(name, ODD[name], legacy) == []


@pytest.mark.parametrize("seed", range(MADE_SHUFFLES))
def test_the_same_answer_on_made_shuffles(seed):
    assert cases.shuffle_differences(f"made {seed}", cases.made_shuffle(seed), legacy) == []


def test_the_same_turns_over_the_recorded_rounds_figures():
    assert cases.script_differences(cases.real_round_script(), legacy) == []


def test_the_same_turns_over_made_rounds_and_they_reach_every_decision():
    reached = cases.Reached()
    found = []
    for seed in SCRIPT_SEEDS:
        found += cases.script_differences(cases.random_script(seed), legacy, reached)
    assert found == []
    wanted = ("turns with a slot", "turns without a slot", "turns after a missed one")
    assert all(reached.counts[name] > 0 for name in wanted), reached.counts


@pytest.mark.parametrize("fails", ["raises", "finds none"])
def test_the_same_two_pass_answer_and_line_when_the_fit_has_none(monkeypatch, fails):
    def no_fit(*_move):
        if fails == "raises":
            raise ValueError("no tracklets")

    frames = RECORDED["C4"][0]
    monkeypatch.setattr(legacy, "fit_shuffle", no_fit)
    monkeypatch.setattr(vf, "fit_shuffle", no_fit)
    old, new = (cases.outcome(lambda side=side: side.tracker.pin_shuffle(frames)) for side in cases.sides(legacy))
    assert old == new
    assert old[0] == "value"
    assert len(old[2]) == (1 if fails == "raises" else 0)


def test_the_constants_are_the_same():
    names = [name for name in dir(legacy) if name.isupper() and not name.startswith("_")]
    paths = {"ASSETS", "NET_PATH", "SPECIAL_PATH", "PLAIN_PATH", "FRAME_PATH"}
    assert paths < set(names)
    for name in names:
        homes = [module for module in (vf, vt) if hasattr(module, name)]
        assert homes, name
        for module in homes:
            old, new = getattr(legacy, name), getattr(module, name)
            if name in paths:
                assert Path(old).resolve() == Path(new).resolve(), name
            else:
                assert cases.plain(old) == cases.plain(new), name


def test_every_public_legacy_name_is_still_there():
    imported = {"annotations", "dataclass", "field", "permutations", "math", "np", "cv2", "os", "sys"}
    names = [name for name in dir(legacy) if not name.startswith("_") and name not in imported]
    assert [name for name in names if not hasattr(vf, name) and not hasattr(vt, name)] == []


def test_the_network_path_is_the_file_the_manifest_names():
    entry = read_manifest(vt.MODELS_FILE).entry(vt.VIOLETTA_MODEL_ID)
    assert Path(vt.NET_PATH).resolve() == entry.file.resolve()


def test_a_network_the_manifest_does_not_describe_is_refused_where_legacy_used_it(tmp_path):
    # Kept on purpose (docs/port-backlog.md): the same network with one byte more after its end
    missing, other = tmp_path / "none.onnx", tmp_path / "other.onnx"
    other.write_bytes(Path(vt.NET_PATH).read_bytes() + b"\x00")
    with pytest.raises(ModelError):
        vt.MseaFinder(str(missing))
    with pytest.raises(cv2.error):
        legacy.MseaFinder(str(missing))
    with pytest.raises(ModelError, match="bytes, the manifest says"):
        vt.MseaFinder(str(other))


@pytest.mark.skipif(not ROUNDS, reason="the recorded rounds are not on this machine (bubut/datasets/raw_recordings)")
@pytest.mark.parametrize("folder", ROUNDS, ids=lambda folder: f"{folder.parts[-2]}/{folder.name}")
def test_the_same_figures_and_answers_over_a_recorded_round(folder):
    threads = cv2.getNumThreads()
    cv2.setNumThreads(1)  # this PC also runs game machines
    try:
        report = cases.round_differences(folder, legacy)
    finally:
        cv2.setNumThreads(threads)
    live = cases.answers_given_live(folder)
    print(f"{folder}: {report.frames} crops, {report.whole_windows} through the networks, "  # noqa: T201
          f"{report.figures} figures, answers {report.answers}, live {live}")
    assert report.differences == []
    assert report.whole_windows > 0
    assert Counter(slot is None for slot, _margin in report.answers)[False] > 0
