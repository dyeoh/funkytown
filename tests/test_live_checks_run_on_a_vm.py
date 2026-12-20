"""The tests/live checks run on a game VM, which has the bot's packages only.

Maple2, 2026-12-20: the assets check stopped at import on the VM. It imported a parity test
module that imports maple_assettools, an offline tool that is not on a VM; on the host,
where the tool is installed, nothing showed.
"""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OFFLINE_TOOLS = ('maple_assettools', 'maple_devtools')     # in the workspace, never on a VM
LIVE_CHECKS = ['tests.live.assets.test_assets_live', 'tests.live.solver.test_rune_live',
               'tests.live.solver.test_captcha_live', 'tests.live.solver.test_lie_detector_live',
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
