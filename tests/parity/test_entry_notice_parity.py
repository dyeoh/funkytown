"""Parity: the legacy bot's entry notice ("starburst") through ``maple_solver.entry_notice`` against the legacy code.

The legacy side is ``legacy_entry_notice_reference``, a frozen verbatim copy of
``src/detection/starburst.py`` and ``src/detection/starburst_text.py`` as the fleet runs them
(main @ f21718aa). The new side is ``maple_solver.entry_notice`` through today's
``src/detection/starburst.py`` and ``src/detection/starburst_text.py``, the adapters over it.

Gate (docs/port-backlog.md, the starburst rows: "recorded rounds: the same clicks"; "the recorded
round of 2026-12-13: held, followed 0.6 s after the jump, confirmed after 1.05 s; banners, the
menu and the COMBO counter never confirmed"): identical, to the bit and of the same type,

* on every recorded entry notice picture and look-alike, four other Lie Detector pictures, the
  dim sequence's screens on three grounds and made pictures (grey, too small, flat, cut off at
  each side, BGRA): the stroke and edge pictures, the frame turned back, the score, the best match
  at every tilt, the best over all tilts and over each tilt's fine neighbours, the text lines,
  the bars, the click crop, the text cut-out at each turn, its features and the text score
  (``entry_notice_cases.still_differences``);
* a detector over each still picture for three rounds of tilts, over mixes of pictures and over
  the 2026-12-13 dim sequence on three grounds: every update's answer and the whole state after it;
* a tracker from each recorded notice's confirmed sighting, held, clicked, moved and jumped;
* the detector and the tracker driven by scripted matches: the legacy tests' cases, the recorded
  round of 2026-12-13 and seeded random runs around every bar, with the functions called in order;
* the text check's weights as the repository has them, missing, and as another file (the one
  place the port differs on purpose: the manifest refuses a file it does not describe).
"""

from __future__ import annotations

import importlib

import numpy as np
import pytest
from maple_solver.entry_notice.strokes import square_kernel, stroke_table

from . import entry_notice_cases as cases
from . import legacy_entry_notice_reference as legacy

sb = importlib.import_module("src.detection.starburst")
st = importlib.import_module("src.detection.starburst_text")
local_settings = importlib.import_module("src.common.local_settings").local_settings

STILLS = cases.still_pictures()
RANDOM_RUNS = 2000
RANDOM_SEEDS = 4


# --- one picture -----------------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(STILLS))
def test_the_same_results_on_each_picture(name):
    assert cases.still_differences(name, STILLS[name], legacy) == []


def test_the_pictures_hold_notices_and_look_alikes():
    """The comparisons above see notices, near misses and frames without a notice, and sightings at every bar."""
    scores = [legacy.best_of(frame, (0.0, *legacy.TILTS)) for name, frame in STILLS.items() if name != "made/bgra"]
    scores = [found.score for found in scores if found is not None]
    assert sum(score >= legacy.MIN_SCORE for score in scores) >= 15  # noqa: PLR2004
    assert sum(legacy.HOLD_MIN <= score < legacy.TILTED_MIN for score in scores) >= 3  # noqa: PLR2004
    assert sum(score < legacy.TRACK_MIN for score in scores) >= 3  # noqa: PLR2004


# --- sequences of real frames ----------------------------------------------------------------------


@pytest.mark.parametrize(("name", "frames", "times"), list(cases.real_detector_runs(legacy)),
                         ids=lambda value: value if isinstance(value, str) else "")
def test_the_same_detector_decisions_on_real_frames(name, frames, times):
    assert cases.detector_differences(name, frames, times, legacy) == []


def test_the_dim_sequence_is_confirmed_as_legacy_confirms_it():
    # held to legacy above; that it is the same story: not on the first frame, on every one after
    screens, times = cases.dim_screens(None)
    detector = sb.StarburstDetector(clock=cases.Clock())
    answers = []
    for screen, at in zip(screens, times, strict=True):
        detector._clock.t = at
        answers.append(detector.update(screen))
    assert answers[0] is False and all(answers[1:])


@pytest.mark.parametrize(("name", "tilt", "seen_of", "steps"), list(cases.real_tracker_runs(legacy)),
                         ids=lambda value: value if isinstance(value, str) else "")
def test_the_same_tracker_decisions_on_real_frames(name, tilt, seen_of, steps):
    assert cases.tracker_differences(name, tilt, seen_of, steps, legacy) == []


# --- scripted matches ------------------------------------------------------------------------------


@pytest.mark.parametrize("run", cases.legacy_test_runs(legacy), ids=lambda run: run.name)
def test_the_same_detector_decisions_on_the_legacy_tests_cases(run):
    assert cases.scripted_detector_differences(run, legacy) == []


@pytest.mark.parametrize("run", cases.legacy_tracker_runs(legacy), ids=lambda run: run.name)
def test_the_same_tracker_decisions_on_the_legacy_tests_cases(run):
    assert cases.scripted_tracker_differences(run, legacy) == []


@pytest.mark.parametrize("seed", range(RANDOM_SEEDS))
def test_the_same_detector_decisions_on_random_runs(seed):
    runs = cases.random_runs(legacy, RANDOM_RUNS // RANDOM_SEEDS, seed)
    found = []
    for run in runs:
        found += cases.scripted_detector_differences(cases.detector_times(run), legacy)
    assert found == []


@pytest.mark.parametrize("seed", range(RANDOM_SEEDS))
def test_the_same_tracker_decisions_on_random_runs(seed):
    runs = cases.random_runs(legacy, RANDOM_RUNS // RANDOM_SEEDS, seed)
    found = []
    for run in runs:
        found += cases.scripted_tracker_differences(run, legacy)
    assert found == []


def test_the_random_runs_reach_every_decision():
    """Over every seed the suite runs, each decision is taken: the runs above test something."""
    runs = [run for seed in range(RANDOM_SEEDS) for run in cases.random_runs(legacy, RANDOM_RUNS // RANDOM_SEEDS, seed)]
    counts = cases.decision_counts(sb, runs)
    print(counts)  # noqa: T201 (the counts, for the record)
    assert all(count > 0 for count in counts.values()), counts


# --- the text check --------------------------------------------------------------------------------


def test_the_same_weights_from_the_repository(capsys):
    st._cache.clear()
    try:
        assert cases.weights_outcomes(st, st.WEIGHTS_PATH) == cases.weights_outcomes(legacy, legacy.WEIGHTS_PATH)
    finally:
        st._cache.clear()
    assert capsys.readouterr().out == ""


def test_the_weights_are_read_once_for_every_score(monkeypatch):
    frame = STILLS["starburst_green.jpg"]
    reads = {"n": 0}
    load = np.load

    def counted(*args, **kwargs):
        reads["n"] += 1
        return load(*args, **kwargs)

    monkeypatch.setattr(np, "load", counted)
    counts, scores = {}, {}
    for side in cases.sides(legacy):
        monkeypatch.setattr(side.text, "_cache", {})
        reads["n"] = 0
        found = side.detection.find_starburst(frame)
        scores[side.name] = cases.plain([side.text.text_score(frame, found), side.text.text_score(frame, found)])
        counts[side.name] = reads["n"]
    assert counts == {"legacy": 1, "new": 1}
    assert scores["legacy"] == scores["new"]


def test_no_weights_without_the_file_and_nothing_said(tmp_path):
    missing = tmp_path / "missing.npy"
    assert cases.weights_outcomes(st, missing) == cases.weights_outcomes(legacy, missing) == (("value", None), "")


def test_weights_of_another_size_are_not_used_by_either(tmp_path):
    wrong = tmp_path / "weights.npy"
    np.save(wrong, np.zeros(100, np.float32))
    (old, old_said), (new, new_said) = cases.weights_outcomes(legacy, wrong), cases.weights_outcomes(st, wrong)
    assert old == new == ("value", None)
    # Kept on purpose (docs/port-backlog.md): the manifest refuses the file before its values are counted
    assert old_said == "[Starburst] text weights have 100 values, 7360 wanted: not used\n"
    assert new_said.startswith("[Starburst] text weights not used: model file weights.npy has")


def test_other_weights_of_the_right_size_are_refused_by_the_manifest(tmp_path):
    # The one difference in what is used (docs/port-backlog.md): legacy took any file of 7360 values
    other = tmp_path / "weights.npy"
    np.save(other, np.ones(7360, np.float32))
    (old, old_said), (new, new_said) = cases.weights_outcomes(legacy, other), cases.weights_outcomes(st, other)
    assert old[0] == "value" and old[1] is not None and old_said == ""
    assert new == ("value", None) and "has sha256" in new_said


@pytest.mark.parametrize("value", [True, False, None, 0, 1, "", "false", [], ["x"]])
def test_the_setting_is_read_alike(monkeypatch, value):
    settings = {} if value is None else {"lie_detector.text_check": value}
    monkeypatch.setattr(local_settings, "get", lambda key, default=None: settings.get(key, default))
    assert st.check_refuses() is legacy.check_refuses()


@pytest.mark.parametrize("score", [None, -1.0, legacy.TEXT_MIN - 1e-9, legacy.TEXT_MIN, 0.0, 1.0, float("nan")])
def test_the_text_bar_is_the_same(score):
    assert st.is_other_text(score) is legacy.is_other_text(score)


def test_the_constants_are_the_same():
    names = [name for name in dir(legacy) if name.isupper() and not name.startswith("_")]
    names.remove("TEMPLATE_PATH")  # a path: the reference's own, of the same file
    names.remove("WEIGHTS_PATH")
    for name in names:
        module = st if hasattr(st, name) and not hasattr(sb, name) else sb
        assert cases.plain(getattr(module, name)) == cases.plain(getattr(legacy, name)), name
    assert cases.plain(square_kernel()) == cases.plain(legacy._KERNEL)
    assert cases.plain(stroke_table()) == cases.plain(legacy._STROKE_TABLE)


def test_the_weights_path_is_the_file_the_manifest_names():
    from pathlib import Path

    from maple_solver.manifest import read_manifest

    entry = read_manifest(st.MODELS_FILE).entry("entry_notice_text")
    assert Path(st.WEIGHTS_PATH).resolve() == entry.file.resolve() == Path(legacy.WEIGHTS_PATH).resolve()


def test_the_template_is_the_same_array_through_the_registry():
    small, full = sb._template()
    old_small, old_full = legacy._template()
    assert cases.plain((small, full)) == cases.plain((old_small, old_full))
    assert legacy._line_bands() == sb.MATCHER.bands


def test_a_detectors_clock_can_be_replaced_as_legacys_could():
    # the legacy tests set detector._clock on a detector made earlier; the dim rule reads the new one
    wandering = next(run for run in cases.legacy_test_runs(legacy) if run.name == "dim wandering")
    answers = {}
    for side in cases.sides(legacy):
        script, first, second = cases._script(wandering), cases.Clock(), cases.Clock()
        detector = side.detection.StarburstDetector(clock=first)
        detector._clock = second
        steps = []
        with cases.scripted(side.detection, script):
            for number, at in enumerate(wandering.times):
                script.frame, second.t = number, at
                steps.append((cases.outcome(lambda detector=detector: detector.update(None)),
                              cases.detector_state(detector)))
        answers[side.name] = steps
    assert answers["legacy"] == answers["new"]
    assert ("value", True) in [answer for answer, _state in answers["new"]]  # dim-confirmed: the new clock was read


def test_weights_the_manifest_describes_with_another_count_print_legacys_line(tmp_path, monkeypatch):
    from maple_solver.manifest import sha256_of

    wrong = tmp_path / "weights.npy"
    np.save(wrong, np.zeros(100, np.float32))
    manifest = tmp_path / "models.toml"
    manifest.write_text(
        "schema_version = 1\n[[model]]\n"
        f'id = "entry_notice_text"\nfile = "weights.npy"\nsize_bytes = {wrong.stat().st_size}\n'
        f'sha256 = "{sha256_of(wrong)}"\nresearch_commit = "unknown"\nadded_in = "test"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(st, "MODELS_FILE", manifest)
    (old, old_said), (new, new_said) = cases.weights_outcomes(legacy, wrong), cases.weights_outcomes(st, wrong)
    assert old == new == ("value", None)
    assert new_said == old_said == "[Starburst] text weights have 100 values, 7360 wanted: not used\n"
