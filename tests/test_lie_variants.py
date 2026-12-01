"""Violetta / figure-tracking minigame windows: found by their "LIE DETECTOR" title, and the bot stops and records."""

import importlib
import os
from pathlib import Path

import cv2
import numpy as np

from src.detection import lie_detector_variants as lv

FIX = Path(__file__).parent / 'fixtures' / 'lie_detector'
ASSETS = Path(lv.ASSET_DIR)


def _scene():
    wall = cv2.imread(str(FIX / 'damage_wall.jpg'))
    frame = np.random.default_rng(0).integers(0, 120, (768, 1366, 3), dtype=np.uint8)
    frame[:wall.shape[0], :wall.shape[1]] = wall[:768, :1366]
    return frame


def _with_title(family, at=(500, 300)):
    frame = _scene()
    sprite = cv2.imread(str(ASSETS / lv.TITLE_FILES[family]), cv2.IMREAD_UNCHANGED)
    h, w = sprite.shape[:2]
    alpha = sprite[..., 3:4].astype(np.float32) / 255
    x, y = at
    frame[y:y + h, x:x + w] = (sprite[..., :3] * alpha + frame[y:y + h, x:x + w] * (1 - alpha)).astype(np.uint8)
    return frame


def test_each_minigame_title_is_found_over_a_busy_scene():
    for family in lv.TITLE_FILES:
        score, found, loc = lv.find_variant(_with_title(family))
        assert found == family and score >= lv.THRESHOLD and abs(loc[0] - 500) <= 1 and abs(loc[1] - 300) <= 1


def test_no_title_no_variant():
    assert lv.find_variant(_scene())[0] < lv.THRESHOLD


def test_detector_fires_once_per_appearance():
    det = lv.VariantDetector(confirm=2)
    window, scene = _with_title('figure'), _scene()
    assert [det.update(f) for f in (window, window, window, scene, window, window)] == \
        [None, 'figure', None, None, None, 'figure']


def test_minigame_stops_the_bot_alerts_and_records(monkeypatch):
    nm = importlib.import_module('src.modules.notifier')
    fake = nm.Notifier.__new__(nm.Notifier)
    fake._frame_counter = nm.Notifier._VARIANT_CHECK_EVERY
    fake._variant_detector = lv.VariantDetector(confirm=1)
    calls = []
    monkeypatch.setattr(nm.config.state_manager, 'set_state', lambda s: calls.append(s.value))
    monkeypatch.setattr(nm, 'release_all_keys', lambda: calls.append('release'))
    monkeypatch.setattr(nm.debug_shots, 'save', lambda cat, label, frame=None, keep=None: calls.append(label))
    monkeypatch.setattr(nm, '_freeze_evidence', lambda reason: calls.append(reason))
    def thread(target, args=(), daemon=False):
        label = 'record' if args else 'solve'          # the recorder gets the family, the solver nothing
        return type('T', (), {'start': lambda self: calls.append(label)})()
    monkeypatch.setattr(nm.threading, 'Thread', thread)
    monkeypatch.setattr(fake, '_alert', lambda kind, message=None: calls.append(kind))
    assert fake._handle_lie_variant(_with_title('violetta')) is True
    assert calls == ['Idle', 'release', 'violetta_detected', 'lie_violetta', 'record', 'solve', 'siren']


def test_a_real_screenshot_of_the_figure_standby_window_is_found():
    shot = cv2.imread(str(FIX / 'figure_standby_user.png'))      # user's screenshot, 2026-11-30
    frame = _scene()
    frame[100:100 + shot.shape[0], 300:300 + shot.shape[1]] = shot
    score, family, _loc = lv.find_variant(frame)
    assert family == 'figure' and score >= lv.THRESHOLD


def test_minigames_go_to_the_burst_recorder(monkeypatch):
    nm = importlib.import_module('src.modules.notifier')
    fake = nm.Notifier.__new__(nm.Notifier)
    clock = [0.0]

    def perf_counter():
        clock[0] += 0.5
        return clock[0]
    monkeypatch.setattr(nm.time, 'perf_counter', perf_counter)
    monkeypatch.setattr(nm.time, 'sleep', lambda s: None)
    monkeypatch.setattr(nm.Notifier, 'VARIANT_RECORD_S', 10.0)
    monkeypatch.setattr(nm.Notifier, 'BURSTS', {'figure': (3.0, 6.0), 'violetta': (0.0, 6.0)})
    monkeypatch.setattr(nm.config, 'capture', type('C', (), {'frame': np.zeros((2, 2, 3), np.uint8)})(),
                        raising=False)
    shots, bursts = [], []

    class Burst:
        saved, dropped = 5, 0

        def __init__(self, root):
            self.root = root

        def run(self, family, until):
            bursts.append((family, until, self.root))
            clock[0] = until
    monkeypatch.setattr(nm, 'BurstRecorder', Burst)
    monkeypatch.setattr(nm.debug_shots, 'save', lambda cat, label, frame=None, keep=None: shots.append(label))
    fake._record_variant('figure', 'round-a')
    assert len(bursts) == 1 and bursts[0][0] == 'figure' and bursts[0][2] == 'round-a'
    assert shots and all(label.startswith('figure_') for label in shots)
    bursts.clear()
    fake._record_variant('violetta', 'round-b')
    assert len(bursts) == 1 and bursts[0][0] == 'violetta'
    bursts.clear()
    fake._record_variant('unknown', 'round-c')
    assert not bursts


def test_burst_recorder_saves_the_window_crop_and_metadata(tmp_path, monkeypatch):
    import json
    from src.modules import burst_recorder as br
    frame = _with_title('figure', at=(208, 109))            # window top-left (200, 100)
    frames = iter([frame.copy() for _ in range(5)])
    current = {'f': None}

    class Capture:
        image_time = 1.0
        window = {'left': 10, 'top': 20}

        @property
        def frame(self):
            current['f'] = next(frames, current['f'])
            return current['f']
    monkeypatch.setattr(br.config, 'capture', Capture(), raising=False)
    clock = [0.0]

    def perf_counter():
        clock[0] += 0.01
        return clock[0]
    monkeypatch.setattr(br.time, 'perf_counter', perf_counter)
    rec = br.BurstRecorder(root=str(tmp_path / 'burst'))
    assert rec.run('figure', until=0.2) == 5
    lines = [json.loads(l) for l in (tmp_path / 'burst' / 'frames.jsonl').read_text().splitlines()]
    assert [l['window'][:2] for l in lines] == [[200, 100]] * 5
    crop = cv2.imread(str(tmp_path / 'burst' / lines[0]['file']))
    assert crop.shape[:2] == (br.WINDOW_H, br.WINDOW_W)


def test_burst_recorder_crops_violetta_and_falls_back_to_the_whole_screen(tmp_path, monkeypatch):
    """The Violetta window (title at 182, 5 in a 441x318 window); the whole screen once it goes."""
    import json
    from src.modules import burst_recorder as br
    with_window = _with_title('violetta', at=(482, 205))   # window top-left (300, 200)
    without = np.zeros((768, 1366, 3), np.uint8)
    reads = {'n': 0}

    class Capture:
        image_time = 1.0
        window = {'left': 0, 'top': 0}

        @property
        def frame(self):                                   # a new image on every read
            reads['n'] += 1
            return (with_window if reads['n'] <= 3 else without).copy()
    monkeypatch.setattr(br.config, 'capture', Capture(), raising=False)
    clock = [0.0]

    def perf_counter():
        clock[0] += 0.05
        return clock[0]
    monkeypatch.setattr(br.time, 'perf_counter', perf_counter)
    monkeypatch.setattr(br.time, 'sleep', lambda s: None)
    br.BurstRecorder(root=str(tmp_path)).run('violetta', until=1.0)
    lines = [json.loads(line) for line in (tmp_path / 'frames.jsonl').read_text().splitlines()]
    crops = [line for line in lines if not line['whole_screen']]
    wholes = [line for line in lines if line['whole_screen']]
    assert crops and crops[0]['window'] == [300, 200, 441, 318]
    assert wholes and wholes[0]['file'].endswith('.jpg') and wholes[0]['window'] == [0, 0, 1366, 768]


def test_each_minigame_round_gets_its_own_folder(tmp_path, monkeypatch):
    from src.common import debug_shots as ds
    monkeypatch.setattr(ds, 'MINIGAME_ROOT', str(tmp_path))
    monkeypatch.setattr(ds, 'KEEP_MINIGAMES', 3)
    first = ds.new_minigame_session('violetta')
    (Path(first) / '00001.png').write_bytes(b'x' * 10)
    second = ds.new_minigame_session('violetta')                # same second: a new folder, not the same
    assert first != second and Path(first, '00001.png').exists()
    assert ds.resolve(f'minigame/{Path(first).name}/00001.png') is not None
    assert f'minigame/{Path(first).name}' in ds.listing()
    ds.new_minigame_session('figure')
    ds.new_minigame_session('figure')                           # past KEEP_MINIGAMES: the oldest goes
    assert not Path(first).exists() and len(list(tmp_path.iterdir())) == 3


def test_old_rounds_go_when_the_space_cap_is_reached(tmp_path, monkeypatch):
    from src.common import debug_shots as ds
    monkeypatch.setattr(ds, 'MINIGAME_ROOT', str(tmp_path))
    monkeypatch.setattr(ds, 'MINIGAME_MAX_BYTES', 100)
    old = ds.new_minigame_session('violetta')
    (Path(old) / 'big.png').write_bytes(b'x' * 150)
    new = ds.new_minigame_session('figure')
    assert not Path(old).exists() and Path(new).exists()
