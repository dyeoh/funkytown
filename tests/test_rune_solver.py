"""The legacy rune solver adapter over maple_solver: what the bot calls and what is legacy-only.

The answers, the fallbacks and the printed lines are compared with the legacy code in
tests/parity/test_rune_parity.py; the network itself is tested in packages/solver.
"""

import hashlib
import importlib
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from maple_solver.manifest import NoModel
from maple_solver.rune.network import RuneNetwork

from src.common import config
from src.common.local_settings import local_settings

rs = importlib.import_module('src.modules.rune_solver')

ROOT = Path(__file__).resolve().parents[1]
META = json.loads((ROOT / 'assets' / 'detection' / 'rune' / 'rune.json').read_text(encoding='utf-8'))
FIELDS = 5 + len(META['classes'])


class _Net:
    """Three empty outputs of the right shapes: a network that fits and finds nothing."""

    def setInput(self, blob):
        self.blob = blob

    def forward(self, names):
        return [np.full((1, 3 * FIELDS, grid, grid), -20.0, np.float32) for grid in (52, 26, 13)[:len(names)]]


@pytest.fixture
def model_folder(tmp_path, monkeypatch):
    """A manifest, rune.json and a small model file that OpenCV 'reads' as _Net; the adapter starts afresh."""
    (tmp_path / 'rune.json').write_text(json.dumps(META), encoding='utf-8')
    model = tmp_path / META['model']
    model.write_bytes(b'stand-in')
    (tmp_path / 'models.toml').write_text(
        'schema_version = 1\n\n[[model]]\nid = "rune"\n'
        f'file = "{META["model"]}"\nsettings = "rune.json"\nsize_bytes = 8\n'
        f'sha256 = "{hashlib.sha256(b"stand-in").hexdigest()}"\nresearch_commit = "unknown"\nadded_in = "test"\n',
        encoding='utf-8')
    reads = []
    monkeypatch.setattr(cv2.dnn, 'readNetFromONNX', lambda path: reads.append(path) or _Net())
    monkeypatch.setattr(rs, 'MODELS_FILE', tmp_path / 'models.toml')
    monkeypatch.setattr(rs, '_solver', None)
    return reads


def test_the_adapter_uses_the_repository_manifest():
    assert rs.MODELS_FILE == ROOT / 'assets' / 'models.toml'
    assert rs.MODELS_FILE.is_file()
    assert rs.API_TIMEOUT_S == (3.0, 10.0)


def test_preload_loads_the_model_once_in_the_background(model_folder, capsys):
    thread = rs.preload()
    assert thread.name == 'rune-model-load'
    assert thread.daemon is True
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert isinstance(rs.local_model(), RuneNetwork)
    assert rs.local_model() is rs.local_model()
    assert model_folder == [str(rs.MODELS_FILE.parent / META['model'])]
    assert '[Rune] Local model ready in' in capsys.readouterr().out


def test_two_callers_at_once_get_the_one_model(model_folder):
    got = []
    callers = [threading.Thread(target=lambda: got.append(rs.local_model())) for _ in range(2)]
    for caller in callers:
        caller.start()
    for caller in callers:
        caller.join(timeout=5)
    assert len(model_folder) == 1
    assert len(got) == 2
    assert got[0] is got[1]


def test_no_model_file_is_no_model_and_the_reason_is_printed(model_folder, capsys):
    (rs.MODELS_FILE.parent / META['model']).unlink()
    model = rs.local_model()
    assert isinstance(model, NoModel)
    printed = capsys.readouterr().out.splitlines()
    assert f'[Rune] Local model not usable: model file {META["model"]} is missing' in printed


def test_the_mode_and_the_address_are_read_on_every_rune(model_folder, monkeypatch, capsys):
    modes, urls = ['local', 'api'], []
    settings = SimpleNamespace(get=lambda key: modes.pop(0))
    monkeypatch.setattr(config, 'gui', SimpleNamespace(settings=SimpleNamespace(auto=SimpleNamespace(
        auto_change_settings=settings))), raising=False)
    monkeypatch.setattr(config, 'capture', SimpleNamespace(frame=np.zeros((768, 1366, 3), np.uint8)), raising=False)
    monkeypatch.setattr(local_settings, 'get_rune_solver_url', lambda: urls.append(1) or 'not a url')
    assert rs.solve_rune() == []                 # local: the network finds nothing, the API is not asked
    assert urls == []
    assert rs.solve_rune() == []                 # api: the address is asked, the request fails, the model finds nothing
    assert urls == [1]
    printed = capsys.readouterr().out
    assert '[Rune] Local model found 0 arrows: []' in printed
    assert '[Rune] Request to rune solver failed:' in printed
    assert '[Rune] API returned insufficient results, falling back to the local model' in printed


def test_the_legacy_copy_is_gone():
    assert not (ROOT / 'src' / 'detection' / 'rune_model.py').exists()
