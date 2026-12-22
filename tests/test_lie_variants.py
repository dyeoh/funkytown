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
    # a real title scores ~1.0: one check is enough (every half second goes to the solver's lock-on)
    det = lv.VariantDetector(confirm=2)
    window, scene = _with_title('figure'), _scene()
    assert [det.update(f) for f in (window, window, window, scene, window, window)] == \
        ['figure', None, None, None, 'figure', None]


def test_a_title_that_is_not_sure_needs_two_checks(monkeypatch):
    scores = iter([0.80, 0.80, 0.80, 0.30, 0.94, 0.96])
    monkeypatch.setattr(lv, 'find_variant', lambda frame: (next(scores), 'figure', (0, 0)))
    det = lv.VariantDetector(confirm=2)
    assert [det.update(None) for _ in range(6)] == [None, 'figure', None, None, None, 'figure']


def _variant_notifier(monkeypatch, tmp_path):
    """(notifier module, a bare Notifier, calls): threads only note their start, nothing touches the disk."""
    nm = importlib.import_module('src.modules.notifier')
    fake = nm.Notifier.__new__(nm.Notifier)
    fake._frame_counter = nm.Notifier._VARIANT_CHECK_EVERY
    fake._variant_detector = lv.VariantDetector(confirm=1)
    calls = []
    monkeypatch.setattr(nm.config.state_manager, 'set_state', lambda s: calls.append(s.value))
    monkeypatch.setattr(nm, 'release_all_keys', lambda: calls.append('release'))
    monkeypatch.setattr(nm.debug_shots, 'save', lambda cat, label, frame=None, keep=None: calls.append(label))
    monkeypatch.setattr(nm, '_freeze_evidence', lambda reason: calls.append(reason))
    monkeypatch.setattr(nm.debug_shots, 'new_minigame_session',
                        lambda family, prune=True: calls.append(('folder', prune)) or str(tmp_path))

    def thread(target, args=(), daemon=False):
        names = {'run': 'solve', '_record_variant': 'record', '_keep_variant_evidence': 'evidence'}
        label = names[target.__name__]
        return type('T', (), {'start': lambda self: calls.append(label), 'is_alive': lambda self: False})()
    monkeypatch.setattr(nm.threading, 'Thread', thread)
    # the solver's own thread (it can tell the round's result): noted like the others, never run
    monkeypatch.setattr(nm, 'SolverThread', lambda solver: thread(solver.run))
    monkeypatch.setattr(fake, '_sound_siren', lambda message, volume=0.75: calls.append('siren'))
    monkeypatch.setattr(fake, '_after_variant',
                        lambda family, session, solver, resume, detected_at: calls.append(('wait', resume)))
    return nm, fake, calls


def test_minigame_stops_the_bot_starts_the_solver_first_then_records_and_alerts(monkeypatch, tmp_path):
    # Maple 2026-12-09: 2.7 s of evidence saving and folder pruning ran before the solver was started
    _nm, fake, calls = _variant_notifier(monkeypatch, tmp_path)
    assert fake._handle_lie_variant(_with_title('violetta')) is True
    # the siren no longer holds this thread: it waits the round out itself, to close the pass notice
    assert calls[:7] == ['Idle', 'release', ('folder', False), 'solve', 'record', 'evidence', 'siren']
    assert calls[7][0] == 'wait' and len(calls) == 8


def test_a_solver_that_cannot_start_still_leaves_the_round_recorded_and_announced(monkeypatch, tmp_path, capsys):
    # a network that is missing or not the manifest's raised here, before the siren: nobody was called
    nm, fake, calls = _variant_notifier(monkeypatch, tmp_path)

    def broken(*args, **kwargs):
        raise RuntimeError('the network is not the file the manifest describes')
    for family, name in (('violetta', 'ViolettaSolver'), ('figure', 'FigureSolver')):
        calls.clear()
        monkeypatch.setattr(nm, name, broken)
        fake._on_variant(family, _with_title(family))
        assert calls[:6] == ['Idle', 'release', ('folder', False), 'record', 'evidence', 'siren'], family
        assert calls[6][0] == 'wait' and len(calls) == 7
        assert f'{family}: its solver could not start (the network is not the file' in capsys.readouterr().out


def test_the_round_is_waited_out_without_a_solver_when_it_could_not_start(monkeypatch, tmp_path):
    nm, fake, _calls = _variant_notifier(monkeypatch, tmp_path)
    handed = []

    def thread(target, args=(), daemon=False):
        return type('T', (), {'start': lambda self: handed.append((target.__name__, args[-1]))})()
    monkeypatch.setattr(nm.threading, 'Thread', thread)
    monkeypatch.setattr(fake, '_after_variant',
                        lambda family, session, solver, resume, detected_at: handed.append(('wait', solver)))

    def broken(log_dir):
        raise OSError('no such file')
    monkeypatch.setattr(nm, 'ViolettaSolver', broken)
    fake._on_variant('violetta', _with_title('violetta'))
    assert handed[0] == ('_record_variant', None) and handed[-1] == ('wait', None)


def test_farming_resumes_after_a_round_only_if_the_bot_was_farming_before(monkeypatch, tmp_path):
    nm, fake, calls = _variant_notifier(monkeypatch, tmp_path)
    states = iter([nm.BotState.ENABLED, nm.BotState.IDLE])
    monkeypatch.setattr(type(nm.config.state_manager), 'state', property(lambda self: next(states)))
    fake._on_variant('violetta', _with_title('violetta'))
    fake._on_variant('violetta', _with_title('violetta'))
    assert [c for c in calls if c[0] == 'wait'] == [('wait', True), ('wait', False)]


def test_a_round_opened_by_the_click_notice_keeps_what_the_notice_path_decided(monkeypatch, tmp_path):
    # the notice path has already stopped the bot: the state no longer says whether it was farming
    _nm, fake, calls = _variant_notifier(monkeypatch, tmp_path)
    fake._on_variant('figure', _with_title('figure'), resume=True)
    assert calls[-1] == ('wait', True)


def test_the_figure_solver_is_told_when_the_window_was_detected(monkeypatch, tmp_path):
    nm, fake, _calls = _variant_notifier(monkeypatch, tmp_path)
    made = []

    class Solver:
        def __init__(self, log_dir, detected_at=None):
            made.append((log_dir, detected_at))

        def run(self):
            pass
    monkeypatch.setattr(nm, 'FigureSolver', Solver)
    before = nm.time.perf_counter()
    fake._handle_lie_variant(_with_title('figure'))
    assert made[0][0] == str(tmp_path) and before <= made[0][1] <= nm.time.perf_counter()


def test_the_evidence_is_kept_off_the_solvers_path_and_a_failure_only_logs(monkeypatch, tmp_path):
    nm = importlib.import_module('src.modules.notifier')
    fake = nm.Notifier.__new__(nm.Notifier)
    done = []

    def save(cat, label, frame=None, keep=None):
        raise OSError('disk full')
    monkeypatch.setattr(nm.debug_shots, 'save', save)
    monkeypatch.setattr(nm, '_freeze_evidence', lambda reason: done.append(reason))
    monkeypatch.setattr(nm.thread_priority, 'set_current',
                        lambda priority: done.append(('priority', priority)))
    fake._keep_variant_evidence('figure', str(tmp_path), np.zeros((40, 60, 3), np.uint8))
    assert done == [('priority', nm.thread_priority.BELOW_NORMAL), 'lie_figure']    # the save failed only
    assert (tmp_path / 'detected.png').exists()


def test_without_a_round_folder_the_solver_still_starts(monkeypatch, tmp_path):
    nm, fake, calls = _variant_notifier(monkeypatch, tmp_path)

    def disk_full(family, prune=True):
        raise OSError('disk full')
    monkeypatch.setattr(nm.debug_shots, 'new_minigame_session', disk_full)
    assert fake._handle_lie_variant(_with_title('figure')) is True
    assert calls[:6] == ['Idle', 'release', 'solve', 'record', 'evidence', 'siren']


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

        def run(self, family, until, raw=False):
            bursts.append((family, until, self.root, raw))
            clock[0] = until
    monkeypatch.setattr(nm, 'BurstRecorder', Burst)
    monkeypatch.setattr(nm.debug_shots, 'save', lambda cat, label, frame=None, keep=None: shots.append(label))
    finished = []
    monkeypatch.setattr(fake, '_finish_raw_burst', lambda session, solver: finished.append(session),
                        raising=False)

    def thread(target, args=(), daemon=False):                     # runs its target when started
        return type('T', (), {'start': lambda self: target(*args)})()
    monkeypatch.setattr(nm.threading, 'Thread', thread)
    fake._record_variant('figure', 'round-a')
    assert len(bursts) == 1 and bursts[0][0] == 'figure' and bursts[0][2] == 'round-a'
    assert bursts[0][3] is True and finished == ['round-a']       # raw beside the solver, written after
    assert shots and all(label.startswith('figure_') for label in shots)
    bursts.clear()
    fake._record_variant('violetta', 'round-b')
    assert len(bursts) == 1 and bursts[0][0] == 'violetta'
    assert bursts[0][3] is False and finished == ['round-a']
    bursts.clear()
    fake._record_variant('unknown', 'round-c')
    assert not bursts


def test_no_screenshot_is_saved_beside_a_running_solver(monkeypatch):
    nm = importlib.import_module('src.modules.notifier')
    fake = nm.Notifier.__new__(nm.Notifier)
    clock = [0.0]

    def perf_counter():
        clock[0] += 0.5
        return clock[0]
    monkeypatch.setattr(nm.time, 'perf_counter', perf_counter)
    monkeypatch.setattr(nm.time, 'sleep', lambda s: None)
    monkeypatch.setattr(nm.Notifier, 'VARIANT_RECORD_S', 10.0)
    monkeypatch.setattr(nm.Notifier, 'BURSTS', {})
    monkeypatch.setattr(nm.config, 'capture', type('C', (), {'frame': np.zeros((2, 2, 3), np.uint8)})(),
                        raising=False)
    shots = []
    monkeypatch.setattr(nm.debug_shots, 'save',
                        lambda cat, label, frame=None, keep=None: shots.append(clock[0]))
    solver = type('T', (), {'is_alive': lambda self: clock[0] < 6.0})()    # the round ends 6 s in
    fake._record_variant('figure', 'round-a', solver)
    assert shots and min(shots) >= 6.0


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


# --- a raw burst: nothing encoded beside the solver (Maple 2026-12-09: 180 ms an update) ---------

def _moving_capture(monkeypatch, br, n, changing=True):
    """A capture whose figure window shows something new on each of N reads (or not); the frames."""
    base = _with_title('figure', at=(208, 109))            # window top-left (200, 100)
    frames = []
    for i in range(n):
        frame = base.copy()
        if changing:
            frame[300:500, 300:700] = (i * 9) % 250        # the play area changes from frame to frame
        frames.append(frame)
    reads = {'n': 0}

    class Capture:
        image_time = 1.0
        window = {'left': 10, 'top': 20}

        @property
        def frame(self):
            reads['n'] += 1
            return frames[min(reads['n'], n) - 1] if reads['n'] <= n else frames[-1]
    monkeypatch.setattr(br.config, 'capture', Capture(), raising=False)
    clock = [0.0]

    def perf_counter():
        clock[0] += 0.01
        return clock[0]
    monkeypatch.setattr(br.time, 'perf_counter', perf_counter)
    return frames


def _index(folder):
    import json
    return [json.loads(line) for line in (folder / 'frames.jsonl').read_text().splitlines()]


def test_a_raw_burst_encodes_nothing_until_it_is_converted(tmp_path, monkeypatch):
    from src.modules import burst_recorder as br
    frames = _moving_capture(monkeypatch, br, 5)
    folder = tmp_path / 'burst'
    rec = br.BurstRecorder(root=str(folder))
    assert rec.run('figure', until=0.3, raw=True) == 5
    assert sorted(p.name for p in folder.iterdir()) == ['frames.bin', 'frames.jsonl']     # no image file yet
    lines = _index(folder)
    assert [line['file'] for line in lines] == [f'{n:05d}.png' for n in range(1, 6)]
    assert [line['offset'] for line in lines] == [i * br.WINDOW_W * br.WINDOW_H * 3 for i in range(5)]

    monkeypatch.setattr(br.time, 'sleep', lambda s: None)
    assert br.convert_raw(str(folder)) == 5
    assert not (folder / 'frames.bin').exists()
    for line, frame in zip(lines, frames, strict=True):
        x, y, w, h = line['window']
        assert np.array_equal(cv2.imread(str(folder / line['file'])), frame[y:y + h, x:x + w])   # lossless
    assert br.convert_raw(str(folder)) == 0                                # nothing left to do


def test_a_faint_change_is_not_a_repeat(tmp_path, monkeypatch):
    # a fading target over a still background changes a handful of pixels: those frames matter most
    from src.modules import burst_recorder as br
    last = np.full((599, 768, 3), 120, np.uint8)
    moved = last.copy()
    moved[300:303, 400:403] += 4
    assert br._repeats(last.copy(), last) and not br._repeats(moved, last)
    assert not br._repeats(last, None) and not br._repeats(last[:10], last)


def test_a_raw_burst_skips_images_that_show_nothing_new(tmp_path, monkeypatch):
    from src.modules import burst_recorder as br
    _moving_capture(monkeypatch, br, 20, changing=False)    # new frame objects, one picture
    rec = br.BurstRecorder(root=str(tmp_path))
    assert rec.run('figure', until=0.4, raw=True) == 1
    assert rec.repeats >= 10
    assert len(_index(tmp_path)) == 1


def test_a_still_scene_is_still_recorded_now_and_then(tmp_path, monkeypatch):
    from src.modules import burst_recorder as br
    monkeypatch.setattr(br, 'REPEAT_KEEP_EVERY_S', 0.05)
    _moving_capture(monkeypatch, br, 20, changing=False)
    rec = br.BurstRecorder(root=str(tmp_path))
    saved = rec.run('figure', until=0.4, raw=True)
    assert saved >= 3 and rec.repeats >= 3 and len(_index(tmp_path)) == saved


def test_a_raw_burst_stops_writing_at_its_size_limit(tmp_path, monkeypatch):
    from src.modules import burst_recorder as br
    monkeypatch.setattr(br, 'RAW_MAX_BYTES', 2 * br.WINDOW_W * br.WINDOW_H * 3)
    _moving_capture(monkeypatch, br, 5)
    rec = br.BurstRecorder(root=str(tmp_path))
    rec.run('figure', until=0.3, raw=True)
    assert len(_index(tmp_path)) == 2 and rec.dropped == 3
    assert (tmp_path / 'frames.bin').stat().st_size == br.RAW_MAX_BYTES


def test_a_disk_that_falls_behind_costs_images_never_the_recorder(tmp_path, monkeypatch):
    import threading

    from src.modules import burst_recorder as br
    frames = _moving_capture(monkeypatch, br, 8)
    release = threading.Event()
    real_write = br.BurstRecorder._write_raw

    def slow_disk(self):
        release.wait(5.0)                                  # nothing is written while the burst runs
        real_write(self)
    monkeypatch.setattr(br.BurstRecorder, '_write_raw', slow_disk)
    monkeypatch.setattr(br, 'RAW_QUEUE_MAX', 3)
    rec = br.BurstRecorder(root=str(tmp_path))
    threading.Timer(0.3, release.set).start()
    rec.run('figure', until=0.3, raw=True)
    assert rec.saved == 3 and rec.dropped == len(frames) - 3
    assert len(_index(tmp_path)) == 3


def test_what_a_killed_bot_left_is_converted_at_the_next_start(tmp_path, monkeypatch):
    import json

    from src.modules import burst_recorder as br
    monkeypatch.setattr(br.time, 'sleep', lambda s: None)
    done, left = tmp_path / '20261209_000000_figure', tmp_path / '20261209_000100_figure'
    done.mkdir()
    (done / 'frames.jsonl').write_text('')                 # a finished round: nothing raw in it
    left.mkdir()
    crops = [np.full((6, 8, 3), value, np.uint8) for value in (10, 20, 30)]
    with open(left / 'frames.bin', 'wb') as f:
        for crop in crops[:2]:
            crop.tofile(f)
        f.write(crops[2].tobytes()[:50])                   # the third was cut short
    lines = [{'file': f'{i + 1:05d}.png', 'offset': i * 144, 'shape': [6, 8, 3]} for i in range(3)]
    (left / 'frames.jsonl').write_text('\n'.join(json.dumps(line) for line in lines) + '\n{"file": "0000')
    assert br.convert_leftovers(str(tmp_path)) == 1
    assert sorted(p.name for p in left.iterdir()) == ['00001.png', '00002.png', 'frames.jsonl']
    assert np.array_equal(cv2.imread(str(left / '00002.png')), crops[1])
    assert br.convert_leftovers(str(tmp_path / 'nowhere')) == 0


def test_a_conversion_told_to_stop_keeps_the_raw_file_for_later(tmp_path, monkeypatch):
    import json

    from src.modules import burst_recorder as br
    monkeypatch.setattr(br.time, 'sleep', lambda s: None)
    crops = [np.full((6, 8, 3), value, np.uint8) for value in (10, 20, 30)]
    with open(tmp_path / 'frames.bin', 'wb') as f:
        for crop in crops:
            crop.tofile(f)
    lines = [{'file': f'{i + 1:05d}.png', 'offset': i * 144, 'shape': [6, 8, 3]} for i in range(3)]
    (tmp_path / 'frames.jsonl').write_text('\n'.join(json.dumps(line) for line in lines) + '\n')
    asked = []
    assert br.convert_raw(str(tmp_path), keep_going=lambda: asked.append(1) or len(asked) < 2) == 1
    assert (tmp_path / 'frames.bin').exists() and (tmp_path / '00001.png').exists()
    assert br.convert_raw(str(tmp_path)) == 2              # the next time finishes it
    assert not (tmp_path / 'frames.bin').exists()


def test_the_raw_images_are_written_out_only_after_the_solver_has_ended(monkeypatch, tmp_path):
    nm = importlib.import_module('src.modules.notifier')
    fake = nm.Notifier.__new__(nm.Notifier)
    steps = []
    solver = type('T', (), {'join': lambda self, timeout=None: steps.append(('join', timeout)),
                            'is_alive': lambda self: False})()
    monkeypatch.setattr(nm, 'convert_raw',
                        lambda session, keep_going=None: steps.append(('convert', keep_going())) or 7)
    monkeypatch.setattr(nm.debug_shots, 'prune_minigames',
                        lambda pause_s=0.0, spare=None: steps.append(('prune', spare)))
    monkeypatch.setattr(nm.thread_priority, 'set_current',
                        lambda priority: steps.append(('priority', priority)))
    fake._finish_raw_burst(str(tmp_path / '20261209_132614_figure'), solver)
    assert steps == [('priority', nm.thread_priority.BELOW_NORMAL), ('join', nm.Notifier.SOLVER_WAIT_S),
                     ('convert', True), ('prune', '20261209_132614_figure')]


def test_a_round_folder_is_made_at_once_and_pruning_spares_the_round_just_recorded(tmp_path, monkeypatch):
    from src.common import debug_shots as ds
    monkeypatch.setattr(ds, 'MINIGAME_ROOT', str(tmp_path))
    monkeypatch.setattr(ds, 'KEEP_MINIGAMES', 2)
    made = [Path(ds.new_minigame_session('figure', prune=False)) for _ in range(4)]
    assert all(folder.exists() for folder in made)                    # nothing pruned on the way in
    ds.prune_minigames(spare=made[0].name)                            # the oldest stays when it is the spare
    assert made[0].exists() and len(list(tmp_path.iterdir())) == 1
    ds.prune_minigames(spare=made[0].name)
    assert made[0].exists()


def test_a_raw_writer_that_dies_does_not_hang_the_recorder(tmp_path, monkeypatch):
    # the disk fails early in the burst: run() must still come back, counting what it could not keep
    from src.modules import burst_recorder as br
    _moving_capture(monkeypatch, br, 40)
    monkeypatch.setattr(br, 'RAW_QUEUE_MAX', 3)
    (tmp_path / 'frames.bin').mkdir()                      # opening it for writing fails
    rec = br.BurstRecorder(root=str(tmp_path))
    rec.run('figure', until=1.0, raw=True)
    assert rec._writer_dead.is_set() and rec.dropped > 0


def test_the_raw_file_is_kept_when_an_image_cannot_be_written(tmp_path, monkeypatch):
    import json

    from src.modules import burst_recorder as br
    monkeypatch.setattr(br.time, 'sleep', lambda s: None)
    crops = [np.full((6, 8, 3), value, np.uint8) for value in (10, 20)]
    with open(tmp_path / 'frames.bin', 'wb') as f:
        for crop in crops:
            crop.tofile(f)
    lines = [{'file': f'{i + 1:05d}.png', 'offset': i * 144, 'shape': [6, 8, 3]} for i in range(2)]
    (tmp_path / 'frames.jsonl').write_text('\n'.join(json.dumps(line) for line in lines) + '\n')
    real = br.cv2.imwrite
    monkeypatch.setattr(br.cv2, 'imwrite', lambda path, image, params=None: not path.endswith('00002.png')
                        and real(path, image, params))
    assert br.convert_raw(str(tmp_path)) == 1
    assert (tmp_path / 'frames.bin').exists()              # the disk was full: nothing is thrown away
    monkeypatch.setattr(br.cv2, 'imwrite', real)
    assert br.convert_raw(str(tmp_path)) == 1 and not (tmp_path / 'frames.bin').exists()


def test_the_start_up_benchmark_waits_for_the_login_and_names_the_state(monkeypatch):
    nm = importlib.import_module('src.modules.notifier')
    fake = nm.Notifier.__new__(nm.Notifier)
    waits, ran = [], []
    logging_in = iter([True, True, False])
    manager = type('M', (), {'is_in_login_flow': lambda self: next(logging_in),
                             'is_pre_login': lambda self: False,
                             'state': type('S', (), {'value': 'Enabled'})()})()
    monkeypatch.setattr(nm.config, 'state_manager', manager)
    monkeypatch.setattr(nm.time, 'sleep', lambda s: waits.append(s))
    monkeypatch.setattr(nm.thread_priority, 'set_current',
                        lambda priority: ran.append(('priority', priority)))
    monkeypatch.setattr(nm, 'convert_leftovers', lambda root: ran.append('leftovers'))
    monkeypatch.setattr(nm, 'benchmark', lambda state='', kind=None: ran.append((kind, state)))
    fake._startup_housekeeping()
    poll = nm.Notifier.STARTUP_POLL_S
    assert waits == [nm.Notifier.STARTUP_HOUSEKEEPING_DELAY_S, poll, poll]
    assert ran == [('priority', nm.thread_priority.BELOW_NORMAL), 'leftovers',
                   ('filter', 'Enabled'), ('paths', 'Enabled')]
