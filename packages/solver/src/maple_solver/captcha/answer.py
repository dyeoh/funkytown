"""The answer of several networks: their vote, and the answer with the game's names weighed in.

Each network reads its own text (its best path); the vote is the one of those texts that the
networks find most likely together. The names answer also weighs the texts the networks find
nearly as likely by whether they are a piece of an NPC or monster name: the names are a
preference among readings, never a filter. A reading in no name stays as the networks read it.

On 18 real strips, each read by networks that had not trained on it (2026-12-11): single
networks 13-16 right, the three together 16. The networks of 2026-12-18, fine-tuned on 37 real
strips, on the 20 readings recorded since 2026-12-12, each read by networks that had not trained
on its word: the vote 14 right, the names 18 (legacy docstring and commit ``ea5eb912``).

Ported from the legacy ``src/detection/captcha_solver.py``; the parity tests in
``tests/parity/test_captcha_parity.py`` hold it to that code.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from maple_core.logging import get_logger
from maple_core.timing import SYSTEM_CLOCK, Clock

from .ctc import LogProbs, best_path, ctc_log_likelihood, prefix_beam
from .names import NameKind, NameList

log = get_logger(__name__)

MIN_ANSWER_LEN = 3
MAX_ANSWER_LEN = 9  # answers seen: 4 to 7 letters
# The names' weight, in log-likelihood summed over the three networks. 12 for a piece of one name
# read best (11 -> 15 of 18; any of 9..20 gave 14 or 15); a join is far likelier by chance (many
# more ends and starts than pieces), so it gets less: 0..9 changed nothing at 12, at 15 it kept
# BinerBa, at 12 for both it typed FuryPu.
NAME_BONUS = 12.0
JOIN_BONUS = 4.0
NAME_SEARCH_S = 3.0  # longer than this (0.4 s at most on the 18): the vote's answer


@dataclass(frozen=True)
class CaptchaReading:
    """What the networks read in one run of strip frames.

    ``answer``: the networks' vote; ``agreement``: the share of the networks that read exactly it;
    ``texts``: each network's own reading, in the order of the settings' networks; ``listed``: the
    answer with the names weighed in, spelled as to type it ('' when read without a name list);
    ``names_timed_out``: the name search ran past its time and ``listed`` is the vote's answer.
    """

    answer: str
    agreement: float
    texts: tuple[str, ...]
    listed: str = ""
    names_timed_out: bool = False


NO_READING = CaptchaReading("", 0.0, ())


@dataclass(frozen=True)
class NameAnswer:
    """The answer with the names weighed in, and whether the search ran out of time (then: the vote's)."""

    text: str
    timed_out: bool = False


def vote(log_probs: Sequence[LogProbs], charset: str) -> CaptchaReading:
    """The reading of several networks' W x classes log-probabilities.

    Each network's best path is a candidate; the answer is the candidate with the highest summed
    log-likelihood over all networks. (Averaging the networks' columns before decoding does not
    work: each puts a letter's peak in its own column. On the held-out real strips this rule read
    89 % of the readings right, the most-common-text rule 86 %.) A text too short to be an answer
    is a candidate only if every network read one: a network that saw nothing must not win with
    "nothing" over the others' answer.
    """
    if not log_probs:
        return NO_READING
    texts = [best_path(lp, charset) for lp in log_probs]
    candidates = sorted({text for text in texts if len(text) >= MIN_ANSWER_LEN}) or sorted(set(texts))
    scores: dict[str, float] = {}
    for text in candidates:
        scores[text] = sum(ctc_log_likelihood(lp, text, charset) for lp in log_probs)
    answer = max(scores, key=lambda text: scores[text])
    return CaptchaReading(answer, texts.count(answer) / len(texts), tuple(texts))


def name_answer(
    log_probs: Sequence[LogProbs],
    charset: str,
    reading: CaptchaReading,
    names: NameList,
    *,
    clock: Clock = SYSTEM_CLOCK,
    time_limit_s: float = NAME_SEARCH_S,
) -> NameAnswer:
    """The answer with the names weighed in, spelled as to type it (symbols put back by ``names``).

    Candidates: each network's ``BEAM_WIDTH`` likeliest texts and its best path, and every
    one-letter change, insertion or drop of those best paths that is a piece of a name or a join
    of two (the rest cannot win: they get no bonus and the networks find them less likely). Score:
    the summed log-likelihood over the networks plus ``NAME_BONUS`` or ``JOIN_BONUS``. A reading
    too short to answer keeps the vote's answer; so does a search past ``time_limit_s``, which is
    then marked ``timed_out``.
    """
    if len(reading.answer) < MIN_ANSWER_LEN:
        return NameAnswer(reading.answer)
    deadline = clock.now() + time_limit_s
    best, best_score = reading.answer, _name_score(log_probs, charset, reading.answer, names)
    for text in _name_candidates(log_probs, charset, reading, names):
        if clock.now() > deadline:
            log.warning("solver.captcha_names_timed_out", limit_s=time_limit_s)
            return NameAnswer(reading.answer, timed_out=True)
        score = _name_score(log_probs, charset, text, names)
        if score > best_score:
            best, best_score = text, score
    return NameAnswer(names.spelling(best))


def one_letter_edits(text: str, charset: str) -> set[str]:
    """``text`` with one letter of ``charset`` changed, inserted or dropped (``text`` itself not included)."""
    edits: set[str] = set()
    for i in range(len(text) + 1):
        edits.update(text[:i] + ch + text[i:] for ch in charset)
        if i < len(text):
            edits.add(text[:i] + text[i + 1 :])
            edits.update(text[:i] + ch + text[i + 1 :] for ch in charset)
    edits.discard(text)
    return edits


def _name_score(log_probs: Sequence[LogProbs], charset: str, text: str, names: NameList) -> float:
    """Summed log-likelihood of ``text`` plus its name bonus."""
    score = sum(ctc_log_likelihood(lp, text, charset) for lp in log_probs)
    kind = names.kind(text)
    if kind == NameKind.PIECE:
        return score + NAME_BONUS
    if kind == NameKind.JOIN:
        return score + JOIN_BONUS
    return score


def _name_candidates(
    log_probs: Sequence[LogProbs], charset: str, reading: CaptchaReading, names: NameList
) -> list[str]:
    """The texts ``name_answer`` scores (sorted, so its result never depends on set order)."""
    texts = set(reading.texts)
    for lp in log_probs:
        texts.update(prefix_beam(lp, charset))
    for text in set(reading.texts):
        texts.update(edit for edit in one_letter_edits(text, charset) if names.kind(edit) is not None)
    return sorted(text for text in texts if MIN_ANSWER_LEN <= len(text) <= MAX_ANSWER_LEN)
