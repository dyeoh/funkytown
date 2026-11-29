"""Trial wiring: MicroWalker hands walks to the vendored closed-loop walker when enabled."""

from src.common import config
from src.common.closed_loop import legacy
from src.common.closed_loop.walker import WalkResult
from src.common.movement import MicroWalker


def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv(legacy.ENV_WALKER, raising=False)
    monkeypatch.setattr(legacy.local_settings, 'get', lambda key, default=None: default)
    assert legacy.enabled() is False


def test_env_enables(monkeypatch):
    monkeypatch.setenv(legacy.ENV_WALKER, 'closed_loop')
    assert legacy.enabled() is True


def test_source_reads_published_sample(monkeypatch):
    monkeypatch.setattr(config, 'player_sample', (120.5, 40.0, 7, 1.25, 238))
    sample = legacy.CaptureSource().latest()
    assert (sample.x, sample.y, sample.seq, sample.captured_at) == (120.5, 40.0, 7, 1.25)


def test_no_sample_falls_back_to_legacy(monkeypatch):
    monkeypatch.setattr(config, 'player_sample', None)
    assert legacy.walk_relative(0.5) is None


def test_result_mapping():
    w = MicroWalker
    codes = (w.WALK_OK, w.WALK_EDGE, w.WALK_STUCK, w.WALK_FAILED)
    assert legacy.to_legacy_result(WalkResult.ARRIVED, *codes) == w.WALK_OK
    assert legacy.to_legacy_result(WalkResult.EDGE, *codes) == w.WALK_EDGE
    assert legacy.to_legacy_result(WalkResult.STUCK, *codes) == w.WALK_STUCK
    # a walk that did not arrive is never reported as OK (Adjust used to trust it)
    for result in (WalkResult.GAVE_UP, WalkResult.TIMEOUT, WalkResult.NO_POSITION):
        assert legacy.to_legacy_result(result, *codes) == w.WALK_FAILED


def test_walker_tolerance_is_inside_adjusts_dead_band():
    from src.routine.components import Adjust
    assert legacy.LEGACY_TOL_REL < Adjust._DEAD_BAND


def test_microwalker_delegates_when_enabled(monkeypatch):
    calls = []
    monkeypatch.setattr(legacy, 'enabled', lambda: True)

    def fake_walk(target_x, log=print):
        calls.append(target_x)
        return None if not calls else type('O', (), {'result': WalkResult.STUCK})()

    monkeypatch.setattr(legacy, 'walk_relative', fake_walk)
    monkeypatch.setattr('src.common.movement.key_up', lambda key: None)
    assert MicroWalker().walk('right', 0.4) == MicroWalker.WALK_STUCK
    assert calls == [0.4]


def test_tolerance_sits_inside_adjust_dead_band():
    from src.routine.components import Adjust
    for width in (150, 188, 238):
        tol_rel = legacy._tuning(width).tol_px / width
        assert tol_rel < Adjust._DEAD_BAND
