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
import inspect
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
    wanted = ("turns with a slot", "turns without a slot", "turns after a missed one", "turns of two moves")
    assert all(reached.counts[name] > 0 for name in wanted), reached.counts


def _no_fit(monkeypatch, fails):
    """On both sides, a fit of one move that raises, or that finds no mapping."""

    def no_fit(*_move):
        if fails == "raises":
            raise ValueError("no tracklets")

    monkeypatch.setattr(legacy, "fit_shuffle", no_fit)
    monkeypatch.setattr(vf, "fit_shuffle", no_fit)


@pytest.mark.parametrize("fails", ["raises", "finds none"])
def test_the_same_two_pass_answer_and_line_when_the_fit_has_none(monkeypatch, fails):
    _no_fit(monkeypatch, fails)
    frames = RECORDED["C4"][0]
    old, new = (cases.outcome(lambda side=side: side.tracker.pin_shuffle(frames)) for side in cases.sides(legacy))
    assert old == new
    assert old[0] == "value"
    assert len(old[2]) == (1 if fails == "raises" else 0)


def test_the_same_line_when_the_frames_cannot_be_read_at_all():
    # the cut to the motion raises, before the fit is asked: legacy's try held both
    frames = [(t, [figure[:3] for figure in figures]) for t, figures in RECORDED["C4"][0]]
    old, new = (cases.outcome(lambda side=side: side.tracker.pin_shuffle(frames)) for side in cases.sides(legacy))
    assert old == new
    assert old[:2] == ("raised", "ValueError")  # the two passes cannot read them either
    assert len(old[2]) == 1
    assert old[2][0].startswith("[Violetta] global fit failed (")


@pytest.mark.parametrize("fails", ["raises", "finds none"])
def test_the_same_turns_of_a_round_answered_by_the_two_passes(monkeypatch, fails):
    _no_fit(monkeypatch, fails)
    reached = cases.Reached()
    assert cases.script_differences(cases.real_round_script(), legacy, reached) == []
    assert reached.counts["turns by the two passes"] == reached.counts["turns"] == 4  # noqa: PLR2004 (the round's turns)


NAMES = cases.legacy_names(legacy)
ADAPTERS = {"fit": vf, "tracker": vt}
PATHS = {"ASSETS", "NET_PATH", "SPECIAL_PATH", "PLAIN_PATH", "FRAME_PATH"}
# Parameters the package names otherwise (docs/legacy-bot.md): nobody passes them by keyword.
RENAMED = {
    "buttons_active": {"window_bgr": "window"},
    "window_present": {"window_bgr": "window", "frame_bgra": "frame_sprite"},
    "RevealReader.__init__": {"special_bgra": "special", "plain_bgra": "plain"},
    "RevealReader.update": {"window_bgr": "window"},
    "MseaFinder.figures": {"window_bgr": "window"},
    "Tracklet.add": {"det": "detection"},
}
ADDED = {"TurnResult.__init__": ["missed_gap_s"]}


def _public(part):
    return [name for name in NAMES[part] if not name.startswith("_")]


@pytest.mark.parametrize("part", sorted(ADAPTERS))
def test_every_public_legacy_name_is_still_in_its_own_module(part):
    adapter = ADAPTERS[part]
    assert len(_public(part)) > 30  # noqa: PLR2004 (the split of the reference found both parts)
    assert [name for name in _public(part) if not hasattr(adapter, name)] == []
    assert [name for name in _public(part) if name not in adapter.__all__] == []


@pytest.mark.parametrize("part", sorted(ADAPTERS))
def test_the_constants_are_the_same(part):
    for name in _public(part):
        if not name.isupper():
            continue
        old, new = getattr(legacy, name), getattr(ADAPTERS[part], name)
        if name in PATHS:
            assert Path(old).resolve() == Path(new).resolve(), name
        else:
            assert cases.plain(old) == cases.plain(new), name


def _callables(module, names):
    """{qualified name: function} of NAMES in MODULE: the functions, and each class's __init__ and public methods."""
    found = {}
    for name in names:
        value = getattr(module, name)
        if inspect.isclass(value):
            for method, function in inspect.getmembers(value, inspect.isfunction):
                if method == "__init__" or not method.startswith("_"):
                    found[f"{name}.{method}"] = function
        elif inspect.isfunction(value):
            found[name] = value
    return found


def _parameters(function, renamed):
    out = []
    for parameter in inspect.signature(function).parameters.values():
        default = parameter.default
        if isinstance(default, str):
            default = Path(default).resolve()  # the network's path: each side spells it from its own folder
        out.append((renamed.get(parameter.name, parameter.name), parameter.kind.name, repr(default)))
    return out


@pytest.mark.parametrize("part", sorted(ADAPTERS))
def test_every_public_signature_is_legacys_but_for_the_listed_names(part):
    old = _callables(legacy, _public(part))
    new = _callables(ADAPTERS[part], _public(part))
    assert old.keys() <= new.keys()
    for name, function in old.items():
        added = ADDED.get(name, [])
        kept = [each for each in _parameters(new[name], {}) if each[0] not in added]
        assert kept == _parameters(function, RENAMED.get(name, {})), name


def test_every_listed_rename_is_one():
    old = {name: function for part in ADAPTERS for name, function in _callables(legacy, _public(part)).items()}
    for name, renamed in RENAMED.items():
        assert renamed.keys() <= inspect.signature(old[name]).parameters.keys(), name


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
          f"{report.figures} figures, {report.unreadable} unreadable, answers {report.answers}, live {live}")
    assert report.differences == []
    assert report.unreadable == 0  # every picture the index names is there and opens
    assert report.whole_windows > 0
    assert Counter(slot is None for slot, _margin in report.answers)[False] > 0
