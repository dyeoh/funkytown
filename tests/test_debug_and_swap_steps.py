"""Debug screenshots (save, prune, safe serving) and swap steps that report failure with False."""

import importlib
import types

import numpy as np
from src.common import config, debug_shots


def test_save_list_and_resolve(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config, 'capture', types.SimpleNamespace(frame=np.zeros((10, 10, 3), np.uint8)), raising=False)
    path = debug_shots.save('cashshop', 'enter ui/missing')
    assert path and path.endswith('_enter_ui_missing.png')
    listing = debug_shots.listing()
    name = listing['debug/cashshop'][0]
    assert debug_shots.resolve(f'debug/cashshop/{name}') is not None


def test_resolve_refuses_traversal_and_other_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for bad in ('../secrets.png', 'debug/../x.png', 'debug/cashshop/../../a.png', 'logs/x.png',
                'debug/cashshop/a.py', 'debug/cash shop/a.png', 'captcha/s/a.exe'):
        assert debug_shots.resolve(bad) is None, bad


def test_prune_keeps_the_newest(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(debug_shots, 'KEEP', 3)
    frame = np.zeros((4, 4, 3), np.uint8)
    for i in range(5):
        debug_shots.save('x', f'n{i}', frame)
    assert len(debug_shots.listing()['debug/x']) == 3


def test_a_step_returning_false_stops_the_swap(monkeypatch):
    nm = importlib.import_module('src.modules.notifier')
    notifier = object.__new__(nm.Notifier)
    events = []
    notifier._alert = lambda kind, message='': events.append(('alert', message))
    notifier._recover_to_game = lambda label: events.append(('recover', label))
    assert notifier._safe_step(lambda: False, 'Store pets', 'MidnightSwap') is False
    assert events[0][0] == 'alert' and 'Store pets' in events[0][1]
    assert events[1] == ('recover', 'MidnightSwap')
    events.clear()
    assert notifier._safe_step(lambda: None, 'Swap to preset 1', 'MidnightSwap') is True
    assert notifier._safe_step(lambda: True, 'Retrieve pets', 'MidnightSwap') is True
    assert not events


def test_previous_session_log_is_archived_not_truncated(tmp_path, monkeypatch):
    from src.common import debug_shots
    monkeypatch.setattr(debug_shots, 'DEBUG_ROOT', str(tmp_path / 'debug'))
    monkeypatch.setattr(debug_shots, 'SESSIONS_DIR', str(tmp_path / 'debug' / 'sessions'))
    monkeypatch.setattr(debug_shots, 'KEEP_SESSIONS', 2)
    log = tmp_path / 'session.log'
    kept = []
    for run in range(3):
        log.write_text(f'run {run}\n', encoding='utf-8')
        kept.append(debug_shots.archive_session_log(str(log)))
        assert not log.exists()
    names = sorted((tmp_path / 'debug' / 'sessions').iterdir())
    assert [p.read_text(encoding='utf-8') for p in names] == ['run 1\n', 'run 2\n']  # newest 2 kept
    assert debug_shots.resolve('debug/sessions/' + names[-1].name) is not None
    assert debug_shots.archive_session_log(str(log)) is None  # nothing to archive


def _debug_root(tmp_path, monkeypatch):
    from src.common import debug_shots
    monkeypatch.setattr(debug_shots, 'DEBUG_ROOT', str(tmp_path / 'debug'))
    return debug_shots


def test_rolling_keeps_only_the_newest_and_an_incident_freezes_them(tmp_path, monkeypatch):
    import numpy as np
    debug_shots = _debug_root(tmp_path, monkeypatch)
    for i in range(5):
        debug_shots.save(debug_shots.ROLLING, f'f{i}', np.full((4, 4, 3), i, np.uint8), keep=3)
    rolling = sorted((tmp_path / 'debug' / 'rolling').iterdir())
    assert len(rolling) == 3
    assert debug_shots.freeze('jail') == 3
    incident = sorted((tmp_path / 'debug' / 'incident').iterdir())
    assert len(incident) == 3 and all('_jail_' in p.name for p in incident)
    assert debug_shots.resolve('debug/incident/' + incident[0].name) is not None
    assert len(list((tmp_path / 'debug' / 'rolling').iterdir())) == 3   # copied, not moved


def test_freeze_without_rolling_frames_is_a_no_op(tmp_path, monkeypatch):
    debug_shots = _debug_root(tmp_path, monkeypatch)
    assert debug_shots.freeze('jail') == 0


def test_notifier_rolls_one_frame_per_interval(monkeypatch):
    import importlib
    import numpy as np
    notifier_mod = importlib.import_module('src.modules.notifier')
    fake = notifier_mod.Notifier.__new__(notifier_mod.Notifier)
    fake._rolled_at = 0.0
    saved = []
    monkeypatch.setattr(notifier_mod.debug_shots, 'save', lambda *a, **k: saved.append(k.get('keep')))
    now = [100.0]
    monkeypatch.setattr(notifier_mod.time, 'perf_counter', lambda: now[0])
    frame = np.zeros((4, 4, 3), np.uint8)
    for t in (100.0, 101.0, 104.9, 105.1, 106.0, 110.2):
        now[0] = t
        fake._roll_evidence(frame)
    assert saved == [fake.ROLLING_KEEP] * 3      # 100.0, 105.1, 110.2
