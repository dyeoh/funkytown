"""The decoding of the networks' columns, their vote, and the answer with the names weighed in."""

from __future__ import annotations

import numpy as np
import pytest
from maple_core.timing import FakeClock
from maple_solver.captcha import ctc
from maple_solver.captcha.answer import (
    JOIN_BONUS,
    MAX_ANSWER_LEN,
    NAME_BONUS,
    NO_READING,
    CaptchaReading,
    NameAnswer,
    name_answer,
    one_letter_edits,
    vote,
)
from maple_solver.captcha.names import NameList
from structlog.testing import capture_logs

CHARSET = "abcdefghijklmnopqrstuvwxyzABDEFGHIJKLMNPQRTY"  # as in the reader's settings file
WIDTH = 48
NAMES = NameList(["PacPinky", "FurPuff", "Dave&Iris", "Airu", "Sly"])


def _columns(letters, sure=0.9, width=WIDTH):
    """W x classes log-probabilities with ``sure`` on each column's class: {col: char}, blank elsewhere."""
    probs = np.full((width, len(CHARSET) + 1), (1 - sure) / len(CHARSET), np.float64)
    classes = np.zeros(width, int)
    for col, ch in letters.items():
        classes[col] = 1 + CHARSET.index(ch)
    probs[np.arange(width), classes] = sure
    return np.log(probs)


def _furvpu(v_sure):
    """Three networks reading 'FurvPu', the 'v' at ``v_sure`` against blank (the true answer: FurPu)."""
    log_probs = _columns({3: "F", 8: "u", 13: "r", 18: "v", 23: "P", 28: "u"})
    log_probs[18] = np.log(np.full(len(CHARSET) + 1, 0.001))
    log_probs[18, ctc.BLANK], log_probs[18, 1 + CHARSET.index("v")] = np.log(1 - v_sure), np.log(v_sure)
    return [log_probs] * 3


class _StepClock(FakeClock):
    """A fake clock that moves on by ``step_s`` every time it is read."""

    def __init__(self, step_s):
        super().__init__()
        self.step_s = step_s
        self.reads = 0

    def now(self):
        self.reads += 1
        self.advance(self.step_s)
        return super().now()


# --- CTC -----------------------------------------------------------------------------------------


def test_best_path_merges_repeats_and_drops_blanks():
    log_probs = _columns({3: "i", 4: "i", 8: "n", 13: "g", 22: "M", 23: "M", 26: "a", 38: "r", 43: "k"})
    assert ctc.best_path(log_probs, CHARSET) == "ingMark"
    assert ctc.best_path(_columns({5: "o", 7: "o"}), CHARSET) == "oo"  # a blank between: two letters
    assert ctc.best_path(_columns({5: "o", 6: "p", 7: "o"}), CHARSET) == "opo"
    assert ctc.best_path(_columns({}), CHARSET) == ""


def test_ctc_log_likelihood_sums_every_placement():
    # two columns, classes (blank, 'a'): 'a' can be a-, -a or aa; '' is --; 'aa' needs a blank between
    log_probs = np.log(np.array([[0.6, 0.4], [0.3, 0.7]]))
    assert np.isclose(ctc.ctc_log_likelihood(log_probs, "a", "a"), np.log(0.4 * 0.3 + 0.6 * 0.7 + 0.4 * 0.7))
    assert np.isclose(ctc.ctc_log_likelihood(log_probs, "", "a"), np.log(0.6 * 0.3))
    assert ctc.ctc_log_likelihood(log_probs, "aa", "a") == -np.inf
    three = np.log(np.full((3, 2), 0.5))
    assert np.isclose(ctc.ctc_log_likelihood(three, "aa", "a"), np.log(0.125))  # only a-a


def test_ctc_log_likelihood_lets_a_letter_follow_another_without_a_blank():
    log_probs = np.log(np.array([[0.1, 0.8, 0.1], [0.1, 0.1, 0.8]]))  # classes blank, 'a', 'b'
    assert np.isclose(ctc.ctc_log_likelihood(log_probs, "ab", "ab"), np.log(0.8 * 0.8))


def test_log_softmax_gives_log_probabilities_along_the_last_axis():
    logits = np.array([[1.0, 2.0, 3.0], [1000.0, 1000.0, 1000.0]])
    out = ctc.log_softmax(logits)
    assert np.allclose(np.exp(out).sum(axis=-1), 1.0)
    assert np.allclose(out[1], np.log(1 / 3))
    assert out[0].argmax() == 2


def test_fuse_is_the_mean_and_the_mean_of_the_strongest_frames():
    features = np.zeros((8, 2, 1, 3), np.float32)
    features[:, 0, 0, 0] = np.arange(8)  # channel 0, column 0: 0..7 over the frames
    fused = ctc.fuse(features, top_share=0.25)
    assert fused.shape == (1, 4, 1, 3)
    assert fused.dtype == np.float32
    assert fused[0, 0, 0, 0] == 3.5  # mean
    assert fused[0, 2, 0, 0] == 6.5  # mean of the strongest quarter (6 and 7)
    assert ctc.fuse(features, top_share=0.0)[0, 2, 0, 0] == 7.0  # at least one frame
    assert ctc.fuse(features[:1], top_share=0.25)[0, 2, 0, 0] == 0.0


def test_the_beam_holds_the_best_path_and_close_rivals():
    log_probs = _furvpu(0.6)[0]
    texts = ctc.prefix_beam(log_probs, CHARSET)
    assert texts[0] == ctc.best_path(log_probs, CHARSET) == "FurvPu"
    assert "FurPu" in texts
    assert len(texts) <= ctc.BEAM_WIDTH
    assert len(ctc.prefix_beam(log_probs, CHARSET, width=3)) == 3


def test_the_beam_reads_a_double_letter_only_with_a_blank_between():
    texts = ctc.prefix_beam(_columns({5: "o", 6: "o"}, sure=0.99), CHARSET)
    assert texts[0] == "o"
    texts = ctc.prefix_beam(_columns({5: "o", 7: "o"}, sure=0.99), CHARSET)
    assert texts[0] == "oo"


def test_the_beam_leaves_out_letters_below_the_floor():
    log_probs = np.full((4, 3), -50.0)
    log_probs[:, 0] = 0.0  # blank sure everywhere; 'a' and 'b' far below the floor
    assert ctc.prefix_beam(log_probs, "ab") == [""]


# --- the vote ------------------------------------------------------------------------------------


def test_vote_takes_the_text_the_networks_agree_on():
    right = _columns({3: "d", 9: "u", 15: "a", 21: "n"})
    wrong = _columns({9: "u", 15: "a", 21: "n"})  # one network misses the first letter
    reading = vote([right, wrong, right], CHARSET)
    assert reading.answer == "duan"
    assert reading.texts == ("duan", "uan", "duan")
    assert np.isclose(reading.agreement, 2 / 3)
    assert reading.listed == ""


def test_vote_compares_networks_that_place_a_letter_in_different_columns():
    shifted = [_columns({10: "M", 20: "a", 30: "d"}), _columns({12: "M", 22: "a", 32: "d"})]
    rival = _columns({11: "M", 21: "b", 31: "d"}, sure=0.95)
    reading = vote([*shifted, rival], CHARSET)
    assert reading.texts == ("Mad", "Mad", "Mbd")
    assert reading.answer == "Mad"
    assert ctc.best_path(np.mean([*shifted, rival], axis=0), CHARSET) != "Mad"


def test_a_network_that_saw_nothing_does_not_win_with_nothing():
    blind = _columns({}, sure=0.999)
    seeing = _columns({3: "d", 9: "u", 15: "a", 21: "n"}, sure=0.6)
    reading = vote([blind, seeing, blind], CHARSET)
    assert reading.answer == "duan"
    assert np.isclose(reading.agreement, 1 / 3)
    assert vote([blind, blind], CHARSET).answer == ""  # nobody read an answer: nothing to type


def test_short_texts_are_candidates_when_every_network_read_one():
    log_probs = [_columns({3: "a", 9: "b"}), _columns({3: "a"}, sure=0.99)]
    reading = vote(log_probs, CHARSET)
    assert reading.texts == ("ab", "a")
    scores = {text: sum(ctc.ctc_log_likelihood(lp, text, CHARSET) for lp in log_probs) for text in ("a", "ab")}
    assert reading.answer == max(scores, key=lambda text: scores[text]) == "ab"
    assert np.isclose(reading.agreement, 1 / 2)


def test_a_tie_goes_to_the_first_text_in_sorted_order():
    log_probs = [_columns({3: "b", 9: "c", 15: "d"}), _columns({3: "a", 9: "c", 15: "d"})]
    reading = vote(log_probs, CHARSET)
    assert reading.texts == ("bcd", "acd")
    assert reading.answer == "acd"


def test_a_three_letter_text_is_an_answer_and_outruns_a_shorter_one():
    unsure_c = _columns({3: "a", 9: "b", 15: "c"}, sure=0.5)
    sure_ab = _columns({3: "a", 9: "b"}, sure=0.99)
    reading = vote([unsure_c, sure_ab], CHARSET)
    assert reading.texts == ("abc", "ab")
    assert reading.answer == "abc"  # "ab" is likelier, but too short to answer while a network read "abc"


def test_vote_lets_a_sure_network_outweigh_two_unsure_ones():
    unsure = _columns({9: "u", 15: "a", 21: "n"}, sure=0.5)
    unsure[3] = np.log(np.full(len(CHARSET) + 1, 0.01))
    unsure[3, 0], unsure[3, 1 + CHARSET.index("d")] = np.log(0.52), np.log(0.48)
    sure = _columns({3: "d", 9: "u", 15: "a", 21: "n"}, sure=0.99)
    reading = vote([unsure, unsure, sure], CHARSET)
    assert reading.answer == "duan"
    assert np.isclose(reading.agreement, 1 / 3)


def test_no_networks_is_no_reading():
    assert vote([], CHARSET) == NO_READING
    assert CaptchaReading("", 0.0, ()) == NO_READING
    assert NO_READING.listed == ""
    assert NO_READING.names_timed_out is False


# --- the names -----------------------------------------------------------------------------------


def test_the_names_outweigh_a_letter_the_networks_were_unsure_of():
    log_probs = _furvpu(0.6)
    reading = vote(log_probs, CHARSET)
    assert reading.answer == "FurvPu"
    assert name_answer(log_probs, CHARSET, reading, NAMES) == NameAnswer("FurPu")


def test_the_names_do_not_outweigh_a_sure_letter():
    log_probs = _furvpu(0.999)  # blank at 0.001: 3 x 6.9 more than the bonus
    reading = vote(log_probs, CHARSET)
    assert name_answer(log_probs, CHARSET, reading, NAMES).text == "FurvPu"


def test_the_bonus_decides_where_the_networks_are_split():
    # 'FurPu' (a piece) against 'FurvPu' (no name): the piece wins below the bonus, not above it
    margin = NAME_BONUS / 3  # per network
    for v_sure, wins in ((0.5, "FurPu"), (1 - np.exp(-margin - 1.0) / 2, "FurvPu")):
        log_probs = _furvpu(min(v_sure, 0.99999))
        reading = vote(log_probs, CHARSET)
        assert name_answer(log_probs, CHARSET, reading, NAMES).text == wins


def _rusl_or_rusk():
    """Three networks reading 'rus' and then 'l' (0.6) or 'k' (0.3): 'rusl' is likelier by 3 x ln 2."""
    log_probs = _columns({3: "r", 8: "u", 13: "s", 18: "l"})
    log_probs[18] = np.log(np.full(len(CHARSET) + 1, 0.1 / (len(CHARSET) - 1)))
    log_probs[18, 1 + CHARSET.index("l")], log_probs[18, 1 + CHARSET.index("k")] = np.log(0.6), np.log(0.3)
    return [log_probs] * 3


def test_a_join_gets_a_smaller_bonus_than_a_piece():
    log_probs = _rusl_or_rusk()
    reading = vote(log_probs, CHARSET)
    assert reading.answer == "rusl"
    joined = NameList(["Airu", "Sly"])  # 'ru' + 'sl': a join
    assert name_answer(log_probs, CHARSET, reading, joined).text == "rusl"
    pieced = NameList(["Airu", "Sly", "Rusk"])  # and 'rusk' a piece: 3 x ln 2 < NAME_BONUS - JOIN_BONUS
    assert 3 * np.log(2) < NAME_BONUS - JOIN_BONUS
    assert (
        name_answer(log_probs, CHARSET, reading, pieced).text == "rusk"
    )  # spelled as read: the name has no symbol there
    lone = NameList(["Rusk"])  # 'rusl' in no name: the piece wins by its whole bonus
    assert name_answer(log_probs, CHARSET, reading, lone).text == "rusk"


def test_a_join_outweighs_no_name():
    log_probs = _columns({3: "r", 8: "u", 13: "s", 18: "l"})
    log_probs[18] = np.log(np.full(len(CHARSET) + 1, 0.1 / (len(CHARSET) - 1)))
    log_probs[18, 1 + CHARSET.index("l")], log_probs[18, 1 + CHARSET.index("q")] = np.log(0.3), np.log(0.6)
    log_probs = [log_probs] * 3  # 'rusq' likelier than 'rusl' by 3 x ln 2, less than JOIN_BONUS
    reading = vote(log_probs, CHARSET)
    assert reading.answer == "rusq"
    assert 3 * np.log(2) < JOIN_BONUS
    assert name_answer(log_probs, CHARSET, reading, NameList(["Airu", "Sly"])).text == "rusl"


def test_a_reading_in_no_name_stays_as_read():
    log_probs = [_columns({3: "q", 9: "b", 15: "k", 21: "w"})] * 3
    reading = vote(log_probs, CHARSET)
    assert name_answer(log_probs, CHARSET, reading, NAMES).text == "qbkw"


def test_the_names_answer_is_spelled_to_type():
    log_probs = [_columns({3: "D", 8: "a", 13: "v", 18: "e", 23: "I", 28: "r"})] * 3
    reading = vote(log_probs, CHARSET)
    assert reading.answer == "DaveIr"
    assert name_answer(log_probs, CHARSET, reading, NAMES).text == "Dave&Ir"


def test_a_search_past_its_time_keeps_the_vote_and_says_so():
    log_probs = _furvpu(0.6)
    reading = vote(log_probs, CHARSET)
    clock = _StepClock(step_s=1.0)
    with capture_logs() as logs:
        found = name_answer(log_probs, CHARSET, reading, NAMES, clock=clock, time_limit_s=0.5)
    assert found == NameAnswer("FurvPu", timed_out=True)
    assert [entry["event"] for entry in logs] == ["solver.captcha_names_timed_out"]
    assert logs[0]["log_level"] == "warning"
    assert logs[0]["limit_s"] == 0.5


def test_a_search_within_its_time_reads_the_clock_once_per_candidate():
    log_probs = _furvpu(0.6)
    reading = vote(log_probs, CHARSET)
    clock = _StepClock(step_s=0.001)
    found = name_answer(log_probs, CHARSET, reading, NAMES, clock=clock, time_limit_s=1000.0)
    assert found == NameAnswer("FurPu")
    assert clock.reads > 10


def test_only_the_beams_and_the_edits_that_are_names_are_scored():
    log_probs = _furvpu(0.6)
    reading = vote(log_probs, CHARSET)
    clock = _StepClock(step_s=0.0)
    name_answer(log_probs, CHARSET, reading, NAMES, clock=clock, time_limit_s=1000.0)
    named_edits = [edit for edit in one_letter_edits("FurvPu", CHARSET) if NAMES.kind(edit) is not None]
    beams = {text for lp in log_probs for text in ctc.prefix_beam(lp, CHARSET)}
    assert 0 < len(named_edits) < 50
    assert clock.reads <= 1 + len(beams | set(named_edits))  # the deadline, then one look per candidate


def test_a_search_that_ends_at_the_time_limit_has_not_run_out():
    log_probs = _furvpu(0.6)
    reading = vote(log_probs, CHARSET)
    assert name_answer(log_probs, CHARSET, reading, NAMES, clock=FakeClock(), time_limit_s=0.0).text == "FurPu"


def test_too_short_a_reading_is_not_looked_up():
    reading = CaptchaReading("ab", 1.0, ("ab", "ab", "ab"))
    clock = _StepClock(step_s=1.0)
    assert name_answer([_columns({3: "a", 9: "b"})] * 3, CHARSET, reading, NAMES, clock=clock) == NameAnswer("ab")
    assert clock.reads == 0


def test_candidates_longer_than_an_answer_are_not_scored():
    long_piece = "abcdefghij"
    names = NameList([long_piece])
    log_probs = [_columns({3 + 4 * i: ch for i, ch in enumerate(long_piece[:-1])}, sure=0.6)] * 3
    reading = vote(log_probs, CHARSET)
    assert len(reading.answer) == MAX_ANSWER_LEN
    assert name_answer(log_probs, CHARSET, reading, names).text != long_piece


def test_one_letter_edits():
    edits = one_letter_edits("ab", "abc")
    assert {"b", "a", "cb", "ac", "abc", "cab", "aab"} <= edits
    assert "ab" not in edits
    assert all(abs(len(e) - 2) <= 1 for e in edits)
    assert one_letter_edits("", "ab") == {"a", "b"}


@pytest.mark.parametrize("width", [1, 2])
def test_one_letter_edits_on_a_one_letter_alphabet(width):
    assert one_letter_edits("a" * width, "a") == {"a" * (width - 1), "a" * (width + 1)}
