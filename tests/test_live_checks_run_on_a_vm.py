"""The tests/live checks run on a game VM, which has the bot's packages only.

Maple2, 2026-12-20: the assets check stopped at import on the VM. It imported a parity test
module that imports maple_assettools, an offline tool that is not on a VM; on the host,
where the tool is installed, nothing showed.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OFFLINE_TOOLS = ('maple_assettools', 'maple_devtools')     # in the workspace, never on a VM
LIVE_CHECKS = ['tests.live.assets.test_assets_live', 'tests.live.solver.test_rune_live',
               'tests.live.solver.test_captcha_live', 'tests.live.solver.test_lie_detector_live',
               'tests.live.solver.test_entry_notice_live', 'tests.live.solver.test_violetta_live',
               'tests.live.solver.test_figure_live',
               'tests.live.matching.test_matching_live']
RUNNER = ROOT / 'scripts' / 'vm' / 'live-check' / 'live_run.py'


@pytest.mark.parametrize('module', LIVE_CHECKS)
def test_a_live_check_imports_without_the_offline_tools(module):
    blocked = ''.join(f'sys.modules[{name!r}] = None; ' for name in OFFLINE_TOOLS)   # importing them now fails
    code = f'import sys; {blocked}import importlib; importlib.import_module({module!r})'
    result = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stderr[-1500:]


def test_the_runner_runs_every_live_check_folder():
    source = RUNNER.read_text(encoding='utf-8')
    for module in LIVE_CHECKS:
        folder = '/'.join(module.split('.')[:3])                 # tests/live/<name>
        assert folder in source, f'{folder} is not run by scripts/vm/live-check/live_run.py'


def test_the_bundle_takes_the_bots_packages_and_no_offline_tool():
    builder = (ROOT / 'scripts' / 'vm' / 'Build-LiveCheckBundle.ps1').read_text(encoding='utf-8')
    line = next(line for line in builder.splitlines() if line.strip().startswith('[string[]]$Package'))
    assert "'solver'" in line and "'vision'" in line
    assert 'assettools' not in line and 'devtools' not in line


def test_the_lie_detector_checks_summary_takes_numpy_numbers():
    # Maple2, 2026-12-21: the check compared for five minutes, then one numpy count (panels seen on
    # live frames: 0) stopped json.dumps, and no summary reached the status page. On the host the
    # live half does not run, so nothing showed.
    code = ('import json, numpy as np\n'
            'from tests.live.solver import lie_detector_check as check\n'
            'numbers = {"panels": np.int64(0), "seen": np.bool_(True), "ms": np.float32(1.5)}\n'
            'text = check.summary_text({"live": numbers})\n'
            'assert json.loads(text) == {"live": {"panels": 0, "seen": True, "ms": 1.5}}, text\n'
            'try:\n'
            '    check.summary_text({"what": object()})\n'
            'except TypeError:\n'
            '    pass\n'
            'else:\n'
            '    raise AssertionError("anything else must still be refused")\n')
    result = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True,
                            timeout=180)
    assert result.returncode == 0, result.stderr[-1500:]


def test_a_scenario_that_ends_otherwise_fails_the_lie_detector_check_only_at_the_waits_it_was_written_for():
    # Maple2, 2026-12-21: the check failed with no difference between the two sides. Its scenario of four
    # wrong answers fills the simulated minute at waits of 1.0; at a VM's 3.5 the fourth reading gets 9
    # frames and the solver gives up, legacy and new alike.
    code = ('from tests.live.solver import lie_detector_check as check\n'
            'live = {"frames": check.MIN_FRAMES}\n'
            'missed = {"scenario_misses": ["four_wrong: no gone_no_notice"]}\n'
            'base = {"differences": [], "live": live, "recorded": missed}\n'
            'assert not check.passed({**base, "timing_multiplier": 1.0})\n'
            'assert check.passed({**base, "timing_multiplier": 3.5})\n'
            'assert not check.passed({**base, "timing_multiplier": 3.5, "differences": ["a frame"]})\n'
            'assert check.passed({**base, "timing_multiplier": 1.0, "recorded": {"scenario_misses": []}})\n'
            'assert check.timing_multiplier() > 0\n')
    result = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True,
                            timeout=180)
    assert result.returncode == 0, result.stderr[-1500:]


def test_the_entry_notice_checks_summary_takes_numpy_numbers_and_its_verdict_ignores_the_waits():
    # PR #83 and #84: a numpy count must not stop the summary, and a verdict must hold at a VM's 3.5 too
    code = ('import json, numpy as np\n'
            'from tests.live.solver import entry_notice_check as check\n'
            'numbers = {"confirmed": np.int64(0), "seen": np.bool_(True), "ms": np.float32(1.5)}\n'
            'assert json.loads(check.summary_text({"live": numbers})) == {"live": {"confirmed": 0, "seen": True, "ms": 1.5}}\n'
            'live = {"frames": check.MIN_FRAMES, "differences": [], "confirmed_with_the_notice_put_on": 1}\n'
            'for multiplier in (1.0, 3.5):\n'
            '    assert check.passed({"differences": [], "live": live, "timing_multiplier": multiplier})\n'
            '    assert not check.passed({"differences": ["a frame"], "live": live, "timing_multiplier": multiplier})\n'
            'assert not check.passed({"differences": [], "live": {**live, "frames": check.MIN_FRAMES - 1}})\n'
            'assert not check.passed({"differences": [], "live": {**live, "confirmed_with_the_notice_put_on": 0}})\n'
            'try:\n'
            '    check.summary_text({"ms": float("nan")})\n'
            'except ValueError:\n'
            '    pass\n'
            'else:\n'
            '    raise AssertionError("not a number must be refused")\n'
            'assert not check.passed({"differences": [], "live": {"error": "no frame"}})\n'
            'assert check.timing_multiplier() > 0\n')
    result = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True,
                            timeout=180)
    assert result.returncode == 0, result.stderr[-1500:]


def test_the_violetta_checks_summary_takes_numpy_numbers_and_its_verdict_ignores_the_waits():
    # PR #83 and #84, as for the entry notice; and a recorded shuffle answered wrong fails it on any machine
    code = ('import json, numpy as np\n'
            'from tests.live.solver import violetta_check as check\n'
            'numbers = {"turns": np.int64(0), "seen": np.bool_(True), "ms": np.float32(1.5)}\n'
            'assert json.loads(check.summary_text({"live": numbers})) == {"live": {"turns": 0, "seen": True, "ms": 1.5}}\n'
            'live = {"frames": check.MIN_FRAMES, "differences": [], "turns_with_a_window_put_on": 1,\n'
            '        "figures_with_a_window_put_on": 4, "start_slot_read": 3, "start_slot_shown": check.shown_start_slot(),\n'
            '        "windows_seen_on_live_frames": 0}\n'
            'good = {"differences": [], "live": live, "recorded": {"recorded_shuffles_answered_wrong": []}}\n'
            'for multiplier in (1.0, 3.5):\n'
            '    assert check.passed({**good, "timing_multiplier": multiplier})\n'
            '    assert not check.passed({**good, "differences": ["a frame"], "timing_multiplier": multiplier})\n'
            'assert not check.passed({**good, "recorded": {"recorded_shuffles_answered_wrong": ["C4"]}})\n'
            'assert not check.passed({**good, "live": {**live, "frames": check.MIN_FRAMES - 1}})\n'
            'assert not check.passed({**good, "live": {**live, "turns_with_a_window_put_on": 0}})\n'
            'assert not check.passed({**good, "live": {**live, "figures_with_a_window_put_on": 0}})\n'
            'for slot in (None, 0):\n'
            '    assert not check.passed({**good, "live": {**live, "start_slot_read": slot}})\n'
            'assert check.passed({**good, "live": {**live, "windows_seen_on_live_frames": 9}})   # a real round\n'
            'assert check.too_small(np.zeros((768, 1366, 3), np.uint8)) is None\n'
            'assert "800x600" in check.too_small(np.zeros((600, 800, 3), np.uint8))\n'
            'assert not check.passed({**good, "live": {"error": "no frame"}})\n'
            'try:\n'
            '    check.summary_text({"ms": float("nan")})\n'
            'except ValueError:\n'
            '    pass\n'
            'else:\n'
            '    raise AssertionError("not a number must be refused")\n'
            'assert check.timing_multiplier() > 0\n')
    result = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True,
                            timeout=180)
    assert result.returncode == 0, result.stderr[-1500:]


def test_the_figure_checks_summary_takes_numpy_numbers_and_its_verdict_ignores_the_waits():
    # PR #83 and #84, as for the entry notice; and a recorded round that was not played to its end fails it
    code = ('import json, numpy as np\n'
            'from tests.live.solver import figure_check as check\n'
            'numbers = {"rounds": np.int64(0), "seen": np.bool_(True), "ms": np.float32(1.5)}\n'
            'assert json.loads(check.summary_text({"live": numbers})) == {"live": {"rounds": 0, "seen": True, "ms": 1.5}}\n'
            'live = {"frames": check.MIN_FRAMES, "differences": [], "standby_windows_seen": 3, "locks_on_live_frames": 0,\n'
            '        "countdown_frames_with_a_lock": 4, "rounds_with_a_window_put_on": 1,\n'
            '        "farthest_from_the_recorded_points_px": 0.0001}\n'
            'good = {"differences": [], "live": live}\n'
            'for multiplier in (1.0, 3.5):\n'
            '    assert check.passed({**good, "timing_multiplier": multiplier})\n'
            '    assert not check.passed({**good, "differences": ["a frame"], "timing_multiplier": multiplier})\n'
            'for name in ("standby_windows_seen", "countdown_frames_with_a_lock", "rounds_with_a_window_put_on"):\n'
            '    assert not check.passed({**good, "live": {**live, name: 0}}), name\n'
            'assert not check.passed({**good, "live": {**live, "frames": check.MIN_FRAMES - 1}})\n'
            'assert not check.passed({**good, "live": {**live, "farthest_from_the_recorded_points_px": 3.0}})\n'
            'assert check.passed({**good, "live": {**live, "locks_on_live_frames": 9}})      # something white and still\n'
            'assert check.too_small(np.zeros((768, 1366, 3), np.uint8)) is None\n'
            'assert "800x600" in check.too_small(np.zeros((600, 800, 3), np.uint8))\n'
            'assert not check.passed({**good, "live": {"error": "no frame"}})\n'
            'try:\n'
            '    check.summary_text({"ms": float("nan")})\n'
            'except ValueError:\n'
            '    pass\n'
            'else:\n'
            '    raise AssertionError("not a number must be refused")\n'
            'assert check.timing_multiplier() > 0\n')
    result = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True,
                            timeout=180)
    assert result.returncode == 0, result.stderr[-1500:]


def test_the_runner_refuses_a_check_it_does_not_have(tmp_path):
    env = {**os.environ, 'LIVE_ONLY': 'lie_detector, captha', 'LIVE_SKIP_WAIT': '1', 'LIVE_OUT': str(tmp_path)}
    result = subprocess.run([sys.executable, str(RUNNER)], capture_output=True, text=True, timeout=60, env=env)
    assert result.returncode == 1
    assert 'no such check: captha' in result.stdout and 'nothing was run' in result.stdout
    assert not (tmp_path / 'all_done.json').exists()            # an earlier run's results are left as they are


def test_the_starter_for_one_check_runs_the_same_runner_as_the_one_for_all():
    folder = RUNNER.parent
    whole = (folder / 'run-live-checks.cmd').read_text(encoding='ascii').splitlines()
    one = (folder / 'run-one-live-check.cmd').read_text(encoding='ascii').splitlines()
    for start in ('set PYTHONPATH=', '"C:\\funkytown\\.venv', 'set MAPLE_LIVE=1'):
        assert [line for line in whole if line.startswith(start)] == [line for line in one if line.startswith(start)]
    assert any(line.startswith('set /p LIVE_ONLY=') for line in one)
    names = re.findall(r'^    \("(\w+)", "tests/live', RUNNER.read_text(encoding='utf-8'), flags=re.MULTILINE)
    assert len(names) >= 8 and 'violetta' in names and 'figure' in names
    offered = next(line for line in one if line.startswith('echo Checks:'))
    assert [name.strip() for name in offered.split(':', 1)[1].split(',')] == names   # it offers the runner's, all of them
