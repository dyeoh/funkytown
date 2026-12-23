"""Parity: the legacy figure trackers through ``maple_solver.figure`` against the legacy code.

The legacy side is ``legacy_figure_reference``, a frozen verbatim copy of ``src/detection/figure``
(develop @ 1f41eed2). The new side is ``maple_solver.figure`` through today's modules in that folder,
the adapters over it.

Gate (docs/port-backlog.md, the figure rows: "the same poses" on slow updates and on the pinned
bundled clip, both trackers, and the filter taking over): identical, to the bit and of the same type,
with the same printed lines,

* on every figure picture of the repository and made ones (``picture_differences``);
* on six kinds of shape at every angle (``shape_differences``) and in the small parts on made numbers
  (``part_differences``);
* over the two recorded countdowns and made ones (``lock_differences``);
* over the bundled recorded frames and drawn rounds, both trackers, with their whole state at every
  update (``bench_clip_match``, ``script_differences``), and the drawn ones reach what a round meets
  rarely;
* over every recorded round on the development PC (``round_differences``); skipped where the
  recordings are not (they are outside the repository).

There is no difference on purpose. ``cv2.magnitude`` is held to one memory alignment for both sides
(``figure_cases.steady_magnitude``): its last digit depends on it, in legacy as well.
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
        pytest.skip("counts the cases of the tests above: run the whole file")
    print("\n".join(f"{REACHED[name]:6d} {name}" for name in RARE))  # noqa: T201 (the counts, with -s)
    assert [name for name in RARE if REACHED[name] == 0] == []


@pytest.mark.parametrize("breaks_at", [-1, 0, 5])
def test_the_line_of_the_take_over_is_legacys(breaks_at):
    # printed once, where legacy printed it: when the tracker is made, or in the update that failed
    script = cases.Script(breaks_at=breaks_at, seconds=1.2)
    drawn = cases.DrawnRound(script)
    said = []
    with cases._Breaks(breaks_at, (LEGACY, NEW)):
        for side in (LEGACY, NEW):
            made: list = []
            lines = [cases.outcome(lambda s=side, m=made: m.append(s.choice.make_tracker(*drawn.lock(), "paths")))[2]]
            for number in range(36):
                t = number / 30
                lines.append(cases.outcome(lambda m=made, t=t: m[0].update(drawn.frame(t), t))[2])
            said.append(lines)
    assert said[0] == said[1]
    assert [line for lines in said[1] for line in lines] == [
        "[FigureSolver] path tracker failed (ValueError: broken): the filter goes on"]


def test_a_frame_that_cannot_be_read_raises_the_same_on_both_sides():
    lock = cases.DrawnRound(cases.Script()).lock()
    grey, small = np.zeros((cases.H, cases.W), np.uint8), np.zeros((40, 60, 3), np.uint8)
    for kind in cases.KINDS:
        for play in (grey, small, None):
            answers = []
            for side in (LEGACY, NEW):
                tracker = side.choice.make_tracker(*lock, kind)
                answers.append(cases.outcome(lambda k=tracker, p=play: k.update(p, 0.1)))
            assert answers[0] == answers[1]
            assert answers[0][0] == "raised"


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


@pytest.mark.parametrize("module", cases.MODULES)
def test_every_public_legacy_name_is_still_in_its_own_module(module):
    old, new = getattr(LEGACY, module), getattr(NEW, module)
    names = _own_names(old)
    assert names
    assert [name for name in names if not hasattr(new, name)] == []
    assert [name for name in names if name not in new.__all__] == []


@pytest.mark.parametrize("module", cases.MODULES)
def test_the_constants_are_the_same(module):
    old, new = getattr(LEGACY, module), getattr(NEW, module)
    constants = [name for name in _own_names(old) if name.isupper()]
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


def _parameters(function) -> list[tuple[str, str]]:
    """The parameters legacy's callers can use: keyword-only ones are the package's additions."""
    return [(parameter.name, repr(parameter.default)) for parameter in inspect.signature(function).parameters.values()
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
