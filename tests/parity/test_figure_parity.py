"""Parity: the legacy figure trackers through ``maple_solver.figure`` against the legacy code.

The legacy side is ``legacy_figure_reference``, a frozen verbatim copy of ``src/detection/figure``
(develop @ 1f41eed2). The new side is ``maple_solver.figure`` through today's modules in that folder,
the adapters over it.

Gate (docs/port-backlog.md, the figure rows: "the same poses" on slow updates and on the pinned
bundled clip, both trackers, and the filter taking over): identical, to the bit and of the same type,
with the same printed lines,

* on every figure picture of the repository and made ones (``picture_differences``);
* on seven kinds of shape at every angle (``shape_differences``) and in the small parts on made numbers
  (``part_differences``);
* over the two recorded countdowns and made ones (``lock_differences``);
* over the bundled recorded frames and drawn rounds, both trackers, with their whole state at every
  update (``bench_clip_match``, ``script_differences``), and the drawn ones reach what a round meets
  rarely;
* over every recorded round on the development PC (``round_differences``); skipped where the
  recordings are not (they are outside the repository).

* when the motion tracker raises in the middle of an update, and in the updates after it
  (``interrupted_differences``), and when what fails is only something like a path tracker.

There is no difference on purpose. ``cv2.magnitude`` is held to one memory alignment for both sides
(``figure_cases.steady_magnitude``): its last digit depends on it, in legacy as well,
and could send two runs of the same code down different paths.
"""

from __future__ import annotations

import ast
import inspect
from collections import Counter
from pathlib import Path

import cv2
import numpy as np
import pytest

from . import figure_cases as cases

LEGACY, NEW = cases.sides()
PICTURES = cases.play_pictures()
COUNTDOWNS = cases.countdowns() | cases.made_countdowns()
ROUNDS = cases.recorded_rounds()
SEEDS = range(12)
UNSTEADY_PX = 1.0  # measured: 0; another CPU may round otherwise
REACHED: Counter = Counter()  # by the drawn rounds and countdowns of this run
RAN: set[tuple[str, str]] = set()
SCRIPTED = [(name, kind) for name, script in cases.SCRIPTS.items() for kind in cases.KINDS
            if script.breaks_at is None or kind == "paths"]  # only the path tracker is made to fail
RARE = (
    "locked by the first way", "locked by the second way", "lock: an earlier, whole mask", "lock: a blob made whole",
    "filter: launched, it moved", "filter: launched, its white had gone", "filter: launched, time was up",
    "filter: faded", "filter: a thin shape", "filter: motion taken for an outlier", "filter: a cue hidden at the pose",
    "filter: START's letters hidden", "filter: a long step taken as several", "filter: a second opinion taken",
    "filter: motion against an earlier frame", "filter: a repeated frame passed over",
    "filter: earlier frames, but no news in them", "filter: the motion tracker jumped",
    "filter: the motion tracker restarted", "clock: several game frames", "the point pulled inside",
    "a second layer removed", "motion: white", "motion: tmpl", "motion: motion", "motion: weak", "motion: coast",
    "motion: reacq", "motion: a far peak seen",
    "paths: turned back at a wall", "paths: the whole field searched", "paths: a jump kept",
    "paths: wide cells after a long step", "paths: motion against an earlier frame", "paths: turned to another angle",
    "paths: another angle ahead once",
    "the path tracker failed", "taken over after the launch",
)


@pytest.fixture(autouse=True)
def one_opencv_thread():
    """As the solver runs (CV_THREADS), and this PC also runs game machines."""
    threads = cv2.getNumThreads()
    cv2.setNumThreads(1)
    yield
    cv2.setNumThreads(threads)


@pytest.mark.parametrize("name", sorted(PICTURES))
def test_the_same_results_on_each_picture(name):
    assert cases.picture_differences(name, PICTURES[name]) == []


@pytest.mark.parametrize("shape", sorted(cases.SHAPES))
def test_the_same_template_samples_cues_and_evidence_of_each_shape(shape):
    clip = np.load(cases.BENCH_CLIP)["frames"]
    mask = cases.shape_mask(cases.SHAPES[shape], 300, 200, 20)
    assert cases.shape_differences(shape, mask, clip[20], clip[18]) == []


@pytest.mark.parametrize("seed", SEEDS)
def test_the_same_small_parts_on_made_numbers(seed):
    assert cases.part_differences(seed) == []


@pytest.mark.parametrize("name", sorted(COUNTDOWNS))
def test_the_same_lock_after_every_frame_of_a_countdown(name):
    reached = cases.Reached()
    with reached.watching(LEGACY):
        assert cases.lock_differences(name, COUNTDOWNS[name], reached) == []
    REACHED.update(reached.counts)
    RAN.add((name, "lock"))


@pytest.mark.parametrize("kind", cases.KINDS)
@pytest.mark.parametrize("every", [1, 2, 4])
def test_the_same_tracking_of_the_bundled_recorded_frames(kind, every):
    match = cases.bench_clip_match(kind, every)
    assert match.differences == []
    assert match.updates == len(range(0, len(np.load(cases.BENCH_CLIP)["times"]), every))


def test_the_filter_gives_the_points_recorded_for_the_bundled_frames():
    clip = np.load(cases.BENCH_CLIP)
    tracker = NEW.choice.make_tracker(tuple(map(float, clip["lock"])), clip["mask"].astype(bool), float(clip["t0"]),
                                      "filter")
    got = np.array([tracker.update(play, float(t)) for play, t in zip(clip["frames"], clip["times"], strict=True)])
    assert np.abs(got - clip["expected"]).max() <= 0.01  # noqa: PLR2004 (as the legacy test)


@pytest.mark.parametrize(("name", "kind"), SCRIPTED)
def test_the_same_tracking_of_a_drawn_round(name, kind):
    reached = cases.Reached()
    match = cases.script_differences(name, cases.SCRIPTS[name], kind, reached)
    assert match.differences == []
    assert match.fields > 0
    assert match.trackers[0].launched
    if cases.SCRIPTS[name].breaks_at is not None:
        assert [tracker.kind for tracker in match.trackers] == ["filter", "filter"]
        assert match.trackers[1].error == "ValueError: broken"
    REACHED.update(reached.counts)
    RAN.add((name, kind))


def test_the_drawn_rounds_and_countdowns_reach_every_rare_case():
    if len(RAN) < len(SCRIPTED) + len(COUNTDOWNS):
        pytest.skip("counts the cases of the tests above: run the whole file, in one process (-p no:xdist)")
    print("\n".join(f"{REACHED[name]:6d} {name}" for name in RARE))  # noqa: T201 (the counts, with -s)
    assert [name for name in RARE if REACHED[name] == 0] == []


@pytest.mark.parametrize("breaks_at", [-1, 0, 5])
def test_the_line_of_the_take_over_is_legacys(breaks_at):
    # printed once, where legacy printed it: when the tracker is made, or in the update that failed
    old, new = cases.take_over_lines(breaks_at)
    assert old == new
    assert [line for lines in new for line in lines] == [cases.TAKE_OVER_LINE]


def test_a_line_another_thread_prints_during_a_call_is_not_taken_for_the_calls(capsys):
    # the capture service of a game VM logs from its own thread while the live check compares calls
    import sys
    import threading

    def call():
        other = threading.Thread(target=lambda: (print("from another thread"), print("its error", file=sys.stderr)))
        other.start()
        other.join()
        print("the call's own line")
        print("the call's own error", file=sys.stderr)
        return 7

    assert cases.outcome(call) == ("value", ("int", 7), ("the call's own line",), ("the call's own error",))
    passed_on = capsys.readouterr()
    assert passed_on.out == "from another thread\n" and passed_on.err == "its error\n"


def test_a_frame_that_cannot_be_read_raises_the_same_on_both_sides():
    answers = cases.unreadable_answers()
    assert [name for name, old, new in answers if old != new] == []
    assert all(old[0] == "raised" for _name, old, _new in answers)


@pytest.mark.parametrize("call", [1, 10])
@pytest.mark.parametrize("stage", cases.INTERRUPTED)
def test_the_same_state_after_an_update_that_raised_in_the_middle(stage, call):
    differences, raised = cases.interrupted_differences(stage, call)
    assert differences == []
    assert raised == 1


def test_earlier_frames_older_than_every_grey_kept_end_the_path_tracker_on_both_sides():
    # docs/port-backlog.md: the grey just made is the oldest and is removed before it is read (KeyError)
    drawn = cases.DrawnRound(cases.Script())
    match = cases.Match("stale", "paths", drawn.lock())
    stale = drawn.frame(0.0)
    with cases.steady_magnitude():
        for number in range(45):
            t = number / 20
            match.update(drawn.frame(t), t, [(stale, -1.0)])
    assert match.differences == []
    assert [tracker.error for tracker in match.trackers] == ["KeyError: -1.0"] * 2


def test_the_adapters_time_the_background_apart():
    clip = np.load(cases.BENCH_CLIP)
    lock = tuple(map(float, clip["lock"])), clip["mask"].astype(bool), float(clip["t0"])
    tracker = NEW.tracker.FigureTracker(*lock)
    for play, t in zip(clip["frames"][:10], clip["times"][:10], strict=True):
        tracker.update(play, float(t))
        assert tracker.pf.background_took[0] > 0
        assert tracker.timings["background"] == tracker.pf.background_took


def test_the_points_stay_together_when_the_magnitudes_arrays_lie_elsewhere():
    # legacy with its arrays held in place against the new side with them moved at every call, on the
    # bundled recorded frames. Measured 2026-12-23, here and on the 24 recorded rounds: the paths' costs
    # differ in the last digits now and then, the paths and the points never did
    clip = np.load(cases.BENCH_CLIP)
    lock = tuple(map(float, clip["lock"])), clip["mask"].astype(bool), float(clip["t0"])
    frames = [(play, float(t)) for play, t in zip(clip["frames"], clip["times"], strict=True)]
    for seed in range(4):
        apart = cases.unsteady_distances(frames, lock, LEGACY.paths.PathTracker, NEW.paths.PathTracker, seed)
        print(f"UNSTEADY {apart.updates} updates: costs differ in {apart.costs_differ}, paths in {apart.paths_differ}, "  # noqa: T201
              f"points at most {max(apart.distances_px):.3g} px apart")
        assert apart.updates > 10  # noqa: PLR2004 (the target had left its place)
        assert max(apart.distances_px) <= UNSTEADY_PX


# --- the names -----------------------------------------------------------------------------------


def _own_names(module) -> list[str]:
    """The public names a legacy module defined at its top level (imports are not counted)."""
    names: list[str] = []
    for node in ast.parse(Path(module.__file__).read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            names += [part.id for target in node.targets for part in ast.walk(target) if isinstance(part, ast.Name)]
    return [name for name in names if not name.startswith("_")]


def _imported_names(module) -> list[str]:
    """The names a legacy module had by import from its neighbours."""
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    return [alias.name for node in tree.body if isinstance(node, ast.ImportFrom) and node.level for alias in node.names]


@pytest.mark.parametrize("module", cases.MODULES)
def test_every_public_legacy_name_is_still_in_its_own_module(module):
    old, new = getattr(LEGACY, module), getattr(NEW, module)
    names = _own_names(old) + _imported_names(old)
    assert names
    assert [name for name in names if not hasattr(new, name)] == []
    assert [name for name in names if name not in new.__all__] == []


@pytest.mark.parametrize("module", cases.MODULES)
def test_the_constants_are_the_same(module):
    old, new = getattr(LEGACY, module), getattr(NEW, module)
    constants = [name for name in _own_names(old) + _imported_names(old) if name.isupper()]
    for name in constants:
        assert cases.plain(getattr(old, name)) == cases.plain(getattr(new, name)), name


def _callables(module) -> dict[str, object]:
    """{qualified name: function} of a module's own functions, and its classes' __init__ and public methods."""
    found = {}
    for name in _own_names(module):
        value = getattr(module, name)
        if inspect.isclass(value):
            for method, function in inspect.getmembers(value, callable):
                if method == "__init__" or not method.startswith("_"):
                    found[f"{name}.{method}"] = function
        elif inspect.isfunction(value):
            found[name] = value
    return found


def _properties(module) -> set[str]:
    """The public properties of a module's own classes, qualified."""
    classes = [getattr(module, name) for name in _own_names(module) if inspect.isclass(getattr(module, name))]
    return {f"{each.__name__}.{name}" for each in classes for name, value in inspect.getmembers(each)
            if isinstance(value, property) and not name.startswith("_")}


@pytest.mark.parametrize("module", cases.MODULES)
def test_every_public_property_is_still_one(module):
    new = getattr(NEW, module)
    for name in _properties(getattr(LEGACY, module)):
        owner, _, attribute = name.partition(".")
        assert isinstance(inspect.getattr_static(getattr(new, owner), attribute), property), name


def _parameters(function) -> list[tuple[str, str, str]]:
    """The parameters legacy's callers can use: keyword-only ones are the package's additions (legacy has none)."""
    return [(parameter.name, parameter.kind.name, repr(parameter.default)) for parameter in inspect.signature(function).parameters.values()
            if parameter.kind is not inspect.Parameter.KEYWORD_ONLY]


@pytest.mark.parametrize("module", cases.MODULES)
def test_every_public_signature_is_legacys(module):
    old, new = _callables(getattr(LEGACY, module)), getattr(NEW, module)
    assert old
    for name, function in old.items():
        owner, _, method = name.partition(".")
        adapted = getattr(new, owner)
        adapted = getattr(adapted, method) if method else adapted
        assert _parameters(adapted) == _parameters(function), name


# --- the recorded rounds -------------------------------------------------------------------------


@pytest.mark.skipif(not ROUNDS, reason="the recorded rounds are not on this machine (bubut/datasets/raw_recordings)")
@pytest.mark.parametrize("place", ROUNDS, ids=lambda place: "/".join(place.parts[-3:]).replace("/burst", ""))
def test_the_same_lock_and_tracking_over_a_recorded_round(place: Path):
    reached = cases.Reached()
    report = cases.round_differences(place, reached=reached)
    summary, rows = cases.live_log(place)
    print(f"ROUND {place}: {report.frames} frames, updates {dict(report.updates)}, fields {dict(report.fields)}, "  # noqa: T201
          f"lock {report.lock}; {cases.agreement_with_live(report, summary, rows)}; "
          f"reached {({name: int(count) for name, count in reached.counts.items() if count})}")
    assert report.differences == []
    assert report.lock is not None
    assert all(count > 0 for count in report.updates.values())
