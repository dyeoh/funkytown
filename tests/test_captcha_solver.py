"""Lie Detector captcha: strip reading, pass notice, notifier flow."""

import importlib
from pathlib import Path

import cv2
import numpy as np
import pytest
from src.detection import captcha_solver as cs
from src.detection.lie_detector import CaptchaDetector
from src.detection.lie_detector_variants import VariantDetector
from src.detection.starburst import StarburstDetector
from src.game import lie_detector as ld
from src.game.lie_detector import _find_pass_notice

FIX = Path(__file__).parent / 'fixtures' / 'lie_detector'


CHARSET = 'abcdefghijklmnopqrstuvwxyzABDEFGHIJKLMNPQRTY'   # as in the reader's meta file
WIDTH = cs.MODEL_W // 4
SMALL_META = '{"charset": "abc", "top_share": 0.25, "models": ["a"]}'   # not the networks' 44 letters


def _columns(letters, sure=0.9, width=WIDTH):
    """W x classes log-probabilities with ``sure`` on each column's class: {col: char}, blank elsewhere."""
    probs = np.full((width, len(CHARSET) + 1), (1 - sure) / len(CHARSET), np.float64)
    classes = np.zeros(width, int)
    for col, ch in letters.items():
        classes[col] = 1 + CHARSET.index(ch)
    probs[np.arange(width), classes] = sure
    return np.log(probs)


def test_best_path_merges_repeats_and_drops_blanks():
    log_probs = _columns({3: 'i', 4: 'i', 8: 'n', 13: 'g', 22: 'M', 23: 'M', 26: 'a', 38: 'r', 43: 'k'})
    assert cs.best_path(log_probs, CHARSET) == 'ingMark'
    assert cs.best_path(_columns({5: 'o', 7: 'o'}), CHARSET) == 'oo'      # a blank between: two letters
    assert cs.best_path(_columns({}), CHARSET) == ''


def test_ctc_log_likelihood_sums_every_placement():
    # two columns, classes (blank, 'a'): 'a' can be a-, -a or aa; '' is --; 'aa' needs a blank between
    probs = np.array([[0.6, 0.4], [0.3, 0.7]])
    log_probs = np.log(probs)
    assert np.isclose(cs.ctc_log_likelihood(log_probs, 'a', 'a'), np.log(0.4 * 0.3 + 0.6 * 0.7 + 0.4 * 0.7))
    assert np.isclose(cs.ctc_log_likelihood(log_probs, '', 'a'), np.log(0.6 * 0.3))
    assert cs.ctc_log_likelihood(log_probs, 'aa', 'a') == -np.inf
    three = np.log(np.array([[0.5, 0.5], [0.5, 0.5], [0.5, 0.5]]))
    assert np.isclose(cs.ctc_log_likelihood(three, 'aa', 'a'), np.log(0.125))   # only a-a


def test_fuse_is_the_mean_and_the_mean_of_the_strongest_frames():
    features = np.zeros((8, 2, 1, 3), np.float32)
    features[:, 0, 0, 0] = np.arange(8)            # channel 0, column 0: 0..7 over the frames
    fused = cs.fuse(features, top_share=0.25)
    assert fused.shape == (1, 4, 1, 3) and fused.dtype == np.float32
    assert fused[0, 0, 0, 0] == 3.5                # mean
    assert fused[0, 2, 0, 0] == 6.5                # mean of the strongest quarter (6 and 7)


def test_vote_takes_the_text_the_networks_agree_on():
    right = _columns({3: 'd', 9: 'u', 15: 'a', 21: 'n'})
    wrong = _columns({9: 'u', 15: 'a', 21: 'n'})           # one network misses the first letter
    reading = cs.vote([right, wrong, right], CHARSET)
    assert reading.answer == 'duan'
    assert reading.texts == ('duan', 'uan', 'duan')
    assert np.isclose(reading.agreement, 2 / 3)


def test_vote_compares_networks_that_place_a_letter_in_different_columns():
    # two networks read 'Mad' two columns apart (no column agrees), a third, surer one reads 'Mbd' in between
    shifted = [_columns({10: 'M', 20: 'a', 30: 'd'}), _columns({12: 'M', 22: 'a', 32: 'd'})]
    rival = _columns({11: 'M', 21: 'b', 31: 'd'}, sure=0.95)
    reading = cs.vote(shifted + [rival], CHARSET)
    assert reading.texts == ('Mad', 'Mad', 'Mbd')
    assert reading.answer == 'Mad'
    # per column the rival would win the middle letter: 'a' has 0.9 in one network at each of its columns
    assert cs.best_path(np.mean(shifted + [rival], axis=0), CHARSET) != 'Mad'


def test_a_network_that_saw_nothing_does_not_win_with_nothing():
    blind = _columns({}, sure=0.999)                       # very sure of an empty strip
    seeing = _columns({3: 'd', 9: 'u', 15: 'a', 21: 'n'}, sure=0.6)
    reading = cs.vote([blind, seeing, blind], CHARSET)
    assert reading.answer == 'duan' and np.isclose(reading.agreement, 1 / 3)
    assert cs.vote([blind, blind], CHARSET).answer == ''   # nobody read an answer: nothing to type


def test_networks_with_other_classes_than_the_meta_file_are_not_used(tmp_path):
    for path in Path(cs.MODEL_DIR).glob('a_*.onnx'):
        (tmp_path / path.name).write_bytes(path.read_bytes())
    if not list(tmp_path.glob('*.onnx')):
        pytest.skip('captcha networks not exported')
    (tmp_path / cs.META_FILE).write_text(SMALL_META, encoding='utf-8')
    assert not cs.ClipReader(str(tmp_path)).available


def test_a_file_that_is_not_a_network_means_no_reader(tmp_path):
    for part in ('frames', 'head'):
        (tmp_path / f'a_{part}.onnx').write_bytes(b'not an onnx file')
    (tmp_path / cs.META_FILE).write_text(SMALL_META, encoding='utf-8')
    assert not cs.ClipReader(str(tmp_path)).available


def test_vote_lets_a_sure_network_outweigh_two_unsure_ones():
    unsure = _columns({9: 'u', 15: 'a', 21: 'n'}, sure=0.5)
    unsure[3] = np.log(np.full(len(CHARSET) + 1, 0.01))
    unsure[3, 0], unsure[3, 1 + CHARSET.index('d')] = np.log(0.52), np.log(0.48)   # 'd' just lost to blank
    sure = _columns({3: 'd', 9: 'u', 15: 'a', 21: 'n'}, sure=0.99)
    reading = cs.vote([unsure, unsure, sure], CHARSET)
    assert reading.answer == 'duan' and np.isclose(reading.agreement, 1 / 3)


def test_no_networks_or_no_frames_is_no_reading(tmp_path):
    assert cs.vote([], CHARSET) == cs.NO_READING
    missing = cs.ClipReader(str(tmp_path))                 # no meta file: not available, reads nothing
    assert not missing.available
    assert missing.read([np.zeros((cs.MODEL_H, cs.MODEL_W, 3), np.uint8)]) == cs.NO_READING
    assert cs.ClipReader().read([]) == cs.NO_READING


def test_a_meta_file_without_its_networks_is_not_available(tmp_path):
    meta = '{"charset": "ab", "top_share": 0.25, "models": ["a"]}'
    (tmp_path / cs.META_FILE).write_text(meta, encoding='utf-8')
    assert not cs.ClipReader(str(tmp_path)).available


@pytest.fixture(scope='module')
def reader():
    loaded = cs.ClipReader()
    if not loaded.available:
        pytest.skip('captcha networks not exported')
    return loaded


@pytest.mark.parametrize('fixture, answer', [
    ('maple2_ingMark_strips.npz', 'ingMark'),      # Maple2 2026-11-29, accepted by the game
    ('real_itmentB_strips.npz', 'itmentB'),        # Maple 2026-12-10
    ('real_Papyru_strips.npz', 'Papyru'),          # one network drops the 'P' at the left edge
    ('real_PacPin_strips.npz', 'PacPin'),
])
def test_networks_read_recorded_strips(reader, fixture, answer):
    strips = np.load(FIX / fixture)['strips'][:cs.READ_FRAMES]
    reading = reader.read(strips)
    assert reading.answer == answer
    assert len(reading.texts) == 3 and reading.agreement >= 2 / 3


def test_readings_of_any_length_follow_each_other(reader):
    strips = np.load(FIX / 'real_PacPin_strips.npz')['strips']
    first = reader.read(strips).answer
    for frames in (1, 16):                                 # the batch size changes between calls
        assert len(reader.read(strips[:frames]).texts) == 3
    assert first == reader.read(strips).answer == 'PacPin'


def test_size_only_capitals_are_answered_in_lower_case(reader):
    assert not set('COSUVWXZ') & set(reader._charset)
    assert set('cosuvwxz') <= set(reader._charset)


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


# ---------------------------------------------------------------------------
# NPC/monster names (2026-12-18): every known answer is a piece of one, or of two side by side
# ---------------------------------------------------------------------------

from src.detection.captcha_names import JOIN, PIECE, NameList  # noqa: E402

NAMES = NameList(['PacPinky', 'FurPuff', 'OrangeMushroom', 'Dave&Iris', "LusterlessSummerDo'oul",
                  'YabberDoo', '[MY]MapleFirecracker', 'MYMapleTV', 'Airu', 'Sly', 'Mr.Du', 'Boogie'])


@pytest.mark.parametrize('text, kind', [
    ('PacPin', PIECE), ('angeM', PIECE), ('nvik', None),
    ('DaveIr', PIECE),                     # symbols are not compared
    ('pacpin', PIECE), ('PACPIN', PIECE),  # nor is case (the game ignores it)
    ('AiruSl', JOIN), ('DuBoogi', JOIN),   # the end of one name, the start of the next
    ('uSlx', None),                        # the second one not from its start
])
def test_names_tell_pieces_and_joins(text, kind):
    assert NAMES.kind(text) == kind


def test_a_piece_never_runs_from_one_name_into_the_next():
    assert NameList(['abc', 'def']).kind('cde') == JOIN    # not PIECE, though the list is abc, def


@pytest.mark.parametrize('text, typed', [
    ('DaveIr', 'Dave&Ir'),     # only Dave & Iris holds it: the & is typed
    ('rDoo', 'rDoo'),          # Yabber Doo gives it plainly (passed in the game as typed)
    ('MYMap', 'MYMap'),        # MY Maple TV gives it plainly
    ('rDoou', "rDo'ou"),       # only Summer Do'oul holds it
    ('PacPin', 'PacPin'),
    ('zzz', 'zzz'),            # in no name: as read
])
def test_symbols_are_put_back_only_when_every_name_has_them(text, typed):
    assert NAMES.spelling(text) == typed


def test_the_name_list_file_loads():
    names = NameList.load()
    if names is None:
        pytest.skip('name list not made (tools/make_captcha_names.py)')
    assert len(names) > 10000
    assert names.kind('PacPin') == PIECE and names.spelling('DaveIr') == 'Dave&Ir'


def test_a_missing_name_list_is_none(tmp_path):
    assert NameList.load(str(tmp_path / 'names.txt')) is None


def _furvpu(v_sure):
    """Three networks reading 'FurvPu', the 'v' at V_SURE against blank (the true answer: FurPu)."""
    log_probs = _columns({3: 'F', 8: 'u', 13: 'r', 18: 'v', 23: 'P', 28: 'u'})
    log_probs[18] = np.log(np.full(len(CHARSET) + 1, 0.001))
    log_probs[18, cs.BLANK], log_probs[18, 1 + CHARSET.index('v')] = np.log(1 - v_sure), np.log(v_sure)
    return [log_probs] * 3


def test_the_names_outweigh_a_letter_the_networks_were_unsure_of():
    log_probs = _furvpu(0.6)
    reading = cs.vote(log_probs, CHARSET)
    assert reading.answer == 'FurvPu'
    assert cs.name_answer(log_probs, CHARSET, reading, NAMES) == 'FurPu'


def test_the_names_do_not_outweigh_a_sure_letter():
    log_probs = _furvpu(0.999)                    # blank at 0.001: 3 x 6.9 more than the bonus
    reading = cs.vote(log_probs, CHARSET)
    assert cs.name_answer(log_probs, CHARSET, reading, NAMES) == 'FurvPu'


def test_a_reading_in_no_name_stays_as_read():
    log_probs = [_columns({3: 'q', 9: 'b', 15: 'k', 21: 'w'})] * 3
    reading = cs.vote(log_probs, CHARSET)
    assert cs.name_answer(log_probs, CHARSET, reading, NAMES) == 'qbkw'


def test_the_names_answer_is_spelled_to_type():
    log_probs = [_columns({3: 'D', 8: 'a', 13: 'v', 18: 'e', 23: 'I', 28: 'r'})] * 3
    reading = cs.vote(log_probs, CHARSET)
    assert reading.answer == 'DaveIr'
    assert cs.name_answer(log_probs, CHARSET, reading, NAMES) == 'Dave&Ir'


def test_a_search_past_its_time_keeps_the_vote():
    log_probs = _furvpu(0.6)
    reading = cs.vote(log_probs, CHARSET)
    assert cs.name_answer(log_probs, CHARSET, reading, NAMES, time_limit=-1.0) == 'FurvPu'


def test_too_short_a_reading_is_not_looked_up():
    reading = cs.Reading('ab', 1.0, ('ab', 'ab', 'ab'))
    assert cs.name_answer([_columns({3: 'a', 9: 'b'})] * 3, CHARSET, reading, NAMES) == 'ab'


def test_the_beam_holds_the_best_path_and_close_rivals():
    log_probs = _furvpu(0.6)[0]
    texts = cs.prefix_beam(log_probs, CHARSET)
    assert texts[0] == cs.best_path(log_probs, CHARSET) == 'FurvPu'
    assert 'FurPu' in texts and len(texts) <= cs.BEAM_WIDTH


def test_one_letter_edits():
    edits = cs.one_letter_edits('ab', 'abc')
    assert {'b', 'a', 'cb', 'ac', 'abc', 'cab', 'aab'} <= edits and 'ab' not in edits
    assert all(abs(len(e) - 2) <= 1 for e in edits)


def test_a_reader_without_a_name_list_has_no_listed_answer(tmp_path):
    assert cs.ClipReader(names=None).read([]) == cs.NO_READING
    assert cs.NO_READING.listed == ''


@pytest.mark.parametrize('fixture, listed', [
    ('maple2_ingMark_strips.npz', 'ingMark'),
    ('real_itmentB_strips.npz', 'itmentB'),
    ('real_Papyru_strips.npz', 'Papyru'),
    ('real_PacPin_strips.npz', 'PacPin'),
])
def test_names_keep_the_recorded_answers(reader, fixture, listed):
    if reader._names is None:
        pytest.skip('name list not made')
    strips = np.load(FIX / fixture)['strips'][:cs.READ_FRAMES]
    assert reader.read(strips).listed == listed
