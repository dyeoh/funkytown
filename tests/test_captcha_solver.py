"""Lie Detector captcha: the reader adapter, pass notice, notifier flow.

The reading itself (the networks, their vote, the names) is tested in packages/solver and
held to the legacy code by tests/parity/test_captcha_parity.py.
"""

import hashlib
import importlib
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_solver.captcha.reader import CaptchaReader
from src.detection import captcha_names as cn
from src.detection import captcha_solver as cs
from src.detection.lie_detector import CaptchaDetector
from src.detection.lie_detector_variants import VariantDetector
from src.detection.starburst import StarburstDetector
from src.game import lie_detector as ld
from src.game.lie_detector import _find_pass_notice

FIX = Path(__file__).parent / 'fixtures' / 'lie_detector'


ROOT = Path(__file__).resolve().parents[1]
CLIP = ROOT / 'assets' / 'detection' / 'lie_detector' / 'captcha_clip'


@pytest.fixture(scope='module')
def reader():
    loaded = cs.ClipReader()
    assert loaded.available
    return loaded


def test_the_adapter_uses_the_repository_manifest_and_name_list():
    assert cs.MODELS_FILE == ROOT / 'assets' / 'models.toml'
    assert cs.MODELS_FILE.is_file()
    assert Path(cn.NAMES_FILE).resolve() == CLIP / 'names.txt'
    assert (cs.READ_FRAMES, cs.MIN_ANSWER_LEN, cs.MODEL_W, cs.MODEL_H) == (70, 3, 192, 48)


@pytest.mark.parametrize('fixture, answer', [
    ('maple2_ingMark_strips.npz', 'ingMark'),      # Maple2 2026-11-29, accepted by the game
    ('real_itmentB_strips.npz', 'itmentB'),        # Maple 2026-12-10
    ('real_Papyru_strips.npz', 'Papyru'),          # one network drops the 'P' at the left edge
    ('real_PacPin_strips.npz', 'PacPin'),
])
def test_the_bots_reader_reads_recorded_strips_with_and_without_the_names(reader, fixture, answer, monkeypatch):
    strips = np.load(FIX / fixture)['strips'][:cs.READ_FRAMES]
    reading = reader.read(strips)
    assert type(reading) is cs.Reading
    assert reading.answer == answer and reading.listed == answer
    assert len(reading.texts) == 3 and reading.agreement >= 2 / 3
    monkeypatch.setattr(reader, '_names', None)  # the same networks with no name list
    plain = reader.read(strips)
    assert (plain.answer, plain.agreement, plain.texts) == (reading.answer, reading.agreement, reading.texts)
    assert plain.listed == ''


def test_no_frames_is_no_reading(reader):
    assert reader.read([]) == cs.NO_READING
    assert cs.NO_READING == ('', 0.0, (), '')


def _manifest(folder, meta='{"charset": "abc", "top_share": 0.25, "models": ["a"]}', files=None):
    """reader.json, network files and a manifest of them in FOLDER."""
    (folder / 'reader.json').write_text(meta, encoding='utf-8')
    files = {'a_frames': b'not an onnx file', 'a_head': b'not an onnx file'} if files is None else files
    entries = []
    for stem, data in files.items():
        (folder / f'{stem}.onnx').write_bytes(data)
        entries.append(f'[[model]]\nid = "captcha_{stem}"\nfile = "{stem}.onnx"\nsettings = "reader.json"\n'
                       f'size_bytes = {len(data)}\nsha256 = "{hashlib.sha256(data).hexdigest()}"\n'
                       'research_commit = "unknown"\nadded_in = "test"\n')
    manifest = folder / 'models.toml'
    manifest.write_text('schema_version = 1\n\n' + '\n'.join(entries), encoding='utf-8')
    return manifest


def test_a_missing_network_file_is_no_reader_and_nothing_is_printed(tmp_path, capsys):
    manifest = _manifest(tmp_path)
    (tmp_path / 'a_head.onnx').unlink()
    missing = cs.ClipReader(str(manifest))  # a path as text, as legacy's callers could give one
    assert not missing.available
    assert '[LieDetector]' not in capsys.readouterr().out


def test_no_settings_file_is_no_reader_and_nothing_is_printed(tmp_path, capsys):
    (tmp_path / 'models.toml').write_text('schema_version = 1\n\n[[model]]\nid = "captcha_a_frames"\n'
                                          'file = "a_frames.onnx"\nsettings = "reader.json"\nsize_bytes = 1\n'
                                          f'sha256 = "{"0" * 64}"\nresearch_commit = "unknown"\n'
                                          'added_in = "test"\n', encoding='utf-8')
    missing = cs.ClipReader(tmp_path / 'models.toml')
    assert not missing.available
    assert missing.read([np.zeros((cs.MODEL_H, cs.MODEL_W, 3), np.uint8)]) == cs.NO_READING
    assert '[LieDetector]' not in capsys.readouterr().out


def test_a_file_that_is_not_a_network_means_no_reader_and_opencvs_words(tmp_path, capsys):
    reader = cs.ClipReader(_manifest(tmp_path))
    assert not reader.available
    assert '[LieDetector] captcha networks not usable: OpenCV(' in capsys.readouterr().out
    assert reader._load_error is None  # not kept: its traceback would hold what the loader had loaded


def test_networks_with_other_letters_than_the_settings_are_not_used(tmp_path, capsys):
    files = {stem: (CLIP / f'{stem}.onnx').read_bytes() for stem in ('a_frames', 'a_head')}
    reader = cs.ClipReader(_manifest(tmp_path, files=files))
    assert not reader.available
    printed = capsys.readouterr().out
    assert "[LieDetector] captcha network 'a': 45 classes, not the meta file's letters" in printed


def test_a_missing_name_list_is_said_and_readings_have_no_names_answer(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cn, 'NAMES_FILE', str(tmp_path / 'names.txt'))
    reader = cs.ClipReader()
    assert reader.available
    assert '[LieDetector] no name list: readings without the names' in capsys.readouterr().out
    strips = np.load(FIX / 'real_PacPin_strips.npz')['strips'][:cs.READ_FRAMES]
    assert reader.read(strips) == ('PacPin', 1.0, ('PacPin',) * 3, '')
    assert cn.load_names(str(tmp_path / 'names.txt')) is None


def test_names_given_to_the_reader_are_used():
    reader = cs.ClipReader(names=cn.NameList(['Papy-rus']))
    strips = np.load(FIX / 'real_Papyru_strips.npz')['strips'][:cs.READ_FRAMES]
    assert reader.read(strips).listed == 'Papy-ru'   # spelled as the given list has it
    assert isinstance(reader._reader, CaptchaReader)


def test_the_names_module_keeps_what_the_name_tool_uses():
    assert cn.letters_of('Dave & Iris') == 'daveiris'
    assert cn.PIECE == 'piece' and cn.JOIN == 'join'
    names = cn.load_names()
    assert names is not None and len(names) > 10000


def test_replay_prints_each_reading_of_a_recording(tmp_path, capsys):
    strips = np.load(FIX / 'real_PacPin_strips.npz')['strips']
    path = tmp_path / 'strips.npz'
    np.savez_compressed(path, strips=np.concatenate([strips, strips[:20]]), attempt=np.array([1] * 70 + [2] * 20))
    cs.replay(str(path))
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith('attempt')]
    assert lines[0] == "attempt 1 frames    0-  69: 'PacPin' (agreement 1.00, each ['PacPin', 'PacPin', 'PacPin'])"
    assert lines[1].startswith('attempt 2 frames    0-  19: ')
    assert len(lines) == 2


def test_the_legacy_reading_code_is_gone():
    text = Path(cs.__file__).read_text(encoding='utf-8')
    assert 'def ctc_log_likelihood' not in text and 'def vote' not in text
    assert 'class NameList' not in Path(cn.__file__).read_text(encoding='utf-8')


def _scene(rng=0):
    return np.random.default_rng(rng).integers(0, 120, (768, 1366, 3), dtype=np.uint8)


def test_pass_notice_found_on_the_real_notice():
    frame = _scene()
    notice = cv2.imread(str(FIX / 'passed_notice_real.png'))   # Maple 03:27, crop at (470, 290)
    frame[290:290 + notice.shape[0], 470:470 + notice.shape[1]] = notice
    point = _find_pass_notice(frame)
    assert point is not None and abs(point[0] - 683) <= 2 and abs(point[1] - 427) <= 2


def _with_real_notice(name='passed_notice_real.png'):
    frame = _scene()
    notice = cv2.imread(str(FIX / name))                       # a crop at (470, 290) of the client
    frame[290:290 + notice.shape[0], 470:470 + notice.shape[1]] = notice
    return frame


def test_pass_notice_found_with_the_mouse_cursor_on_its_ok_button():
    # Maple 2026-12-14 05:24: the second answer was right, but the cursor was still where the answer
    # box had been, on the corner of the notice's OK button. The button matched at 0.974, under the
    # 0.98 it then needed, the notice went unseen for the whole 8 s and the round was counted as failed.
    point = _find_pass_notice(_with_real_notice('passed_notice_cursor_on_ok.png'))
    assert point is not None and abs(point[0] - 683) <= 2 and abs(point[1] - 427) <= 2


@pytest.mark.parametrize('dx', range(-20, 90, 10))
@pytest.mark.parametrize('dy', range(-20, 30, 6))
def test_pass_notice_found_whatever_lies_on_the_ok_button(dx, dy):
    frame = _with_real_notice()
    frame[414 + dy:414 + dy + 32, 642 + dx:642 + dx + 32] = 255        # something opaque, cursor-sized
    point = _find_pass_notice(frame)
    assert point is not None and abs(point[0] - 683) <= 3 and abs(point[1] - 427) <= 3


def test_pass_notice_over_another_dialog_with_its_own_ok_button():
    # the character had died: the resurrect dialog, with the same OK sprite, lay under the notice
    from src.game.lie_detector import _OK_SPRITES
    frame = _with_real_notice()
    other_ok = _OK_SPRITES[0][0]
    frame[452:452 + other_ok.shape[0], 595:595 + other_ok.shape[1]] = other_ok
    point = _find_pass_notice(frame)
    assert point is not None and abs(point[0] - 683) <= 2 and abs(point[1] - 427) <= 2


def test_pass_notice_needs_the_passed_text():
    frame = _scene()
    notice = cv2.imread(str(FIX / 'passed_notice_real.png')).copy()
    notice[20:75, :] = notice[20:21, :]   # same popup and OK, the message rows blanked to the header colour
    frame[290:290 + notice.shape[0], 470:470 + notice.shape[1]] = notice
    assert _find_pass_notice(frame) is None


def test_room_of_truth_is_not_a_pass():
    frame = np.zeros((768, 1366, 3), np.uint8)
    jail = cv2.imread(str(FIX / 'room_of_truth.jpg'))
    frame[80:80 + jail.shape[0], 380:380 + jail.shape[1]] = jail
    assert _find_pass_notice(frame) is None
    assert _find_pass_notice(_scene(1)) is None


def _notifier_with_panel(monkeypatch, calls, outcome):
    notifier_mod = importlib.import_module('src.modules.notifier')
    fake = notifier_mod.Notifier.__new__(notifier_mod.Notifier)
    fake._frame_counter = 3
    fake._captcha_detector = CaptchaDetector(confirm=1)
    fake._variant_detector = VariantDetector()
    fake._starburst_detector = StarburstDetector()
    panel = np.random.default_rng(0).integers(0, 120, (768, 1366, 3), dtype=np.uint8)
    crop = cv2.imread(str(FIX / 'panel_58s.jpg'))
    panel[290:290 + crop.shape[0], 380:380 + crop.shape[1]] = crop
    monkeypatch.setattr(notifier_mod, 'release_all_keys', lambda: calls.append('release'))
    monkeypatch.setattr(notifier_mod.config.state_manager, 'set_state', lambda s: calls.append(s.value))
    monkeypatch.setattr(type(notifier_mod.config.state_manager), 'state',
                        property(lambda _self: notifier_mod.BotState.ENABLED))
    monkeypatch.setattr(notifier_mod.lie_detector_solver, 'solve',
                        lambda frame, loc: calls.append(('solve', loc)) or outcome)
    monkeypatch.setattr(notifier_mod.lie_detector_solver, 'record_until_gone',
                        lambda loc, on_passed=None: calls.append('recording'))
    monkeypatch.setattr(fake, '_alert', lambda name, **k: calls.append(name), raising=False)
    monkeypatch.setattr(fake, '_ping', lambda name, **k: calls.append(name), raising=False)
    return fake, panel


def test_notifier_solves_then_resumes(monkeypatch, on_farming_map):
    calls = []
    fake, panel = _notifier_with_panel(monkeypatch, calls, ld.PASSED)
    assert fake._handle_lie_detector(panel) is True
    assert calls[:2] == ['Idle', 'release']
    assert calls[2][0] == 'solve' and abs(calls[2][1][0] - 403) <= 2
    assert calls[3:] == ['ding', 'Enabled']


def test_notifier_alerts_when_unsolved(monkeypatch):
    calls = []
    fake, panel = _notifier_with_panel(monkeypatch, calls, ld.FAILED)
    assert fake._handle_lie_detector(panel) is True
    assert calls[3:] == ['recording', 'siren']


def test_notifier_resumes_quietly_after_false_alarm(monkeypatch, on_farming_map):
    calls = []
    fake, panel = _notifier_with_panel(monkeypatch, calls, ld.FALSE_ALARM)
    assert fake._handle_lie_detector(panel) is True
    assert calls[3:] == ['Enabled']                  # no siren, no recording, no ding


class _Recorder:
    def __init__(self):
        self.events = []

    def event(self, kind, **data):
        self.events.append(kind)


def test_solver_calls_a_vanished_panel_a_false_alarm(monkeypatch):
    solver = ld.LieDetectorSolver(reader=type('R', (), {'available': True})())
    monkeypatch.setattr(solver, '_read', lambda *a: None)          # gone before a reading
    monkeypatch.setattr(solver, '_find_panel', lambda *a: None)    # and not back
    recorder = _Recorder()
    assert solver._attempts((900, 120), recorder) == ld.FALSE_ALARM
    assert 'false_alarm' in recorder.events


def test_solver_fails_when_a_read_panel_then_vanishes(monkeypatch):
    solver = ld.LieDetectorSolver(reader=type('R', (), {'available': True})())
    reads = iter([('abc', 0.3, 70, 'frames')])
    monkeypatch.setattr(solver, '_read', lambda *a: next(reads, None))
    monkeypatch.setattr(solver, '_enter', lambda *a, **k: None)
    monkeypatch.setattr(solver, '_outcome', lambda rec: (False, None))  # wrong, no panel after
    assert solver._attempts((900, 120), _Recorder()) == ld.FAILED
