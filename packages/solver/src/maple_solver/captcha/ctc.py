"""CTC decoding of one network's output: W columns x classes of log-probabilities, class 0 the blank.

Each network scores every letter of the settings' charset (classes 1..) and the blank
(class 0, "no letter in this column") for each column of the strip. A text is read off by
merging repeats and dropping blanks; how likely a text is counts every way of placing its
letters over the columns.

Ported from the legacy ``src/detection/captcha_solver.py``; the parity tests in
``tests/parity/test_captcha_parity.py`` hold it to that code.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray

BLANK = 0  # the CTC class for "no letter in this column"
BEAM_WIDTH = 40  # texts kept per network by the prefix beam search
BEAM_LETTERS = 8  # classes tried per column (the likeliest ones) ...
BEAM_FLOOR = -9.0  # ... unless less likely than this (log-probability)

LogProbs = NDArray[Any]  # W columns x classes, log-probabilities
Beams = dict[str, tuple[Any, Any]]  # text -> (log P ending in blank, log P ending in its last letter)


def log_softmax(logits: NDArray[Any]) -> NDArray[Any]:
    """Log-softmax along the last axis."""
    z = logits - logits.max(axis=-1, keepdims=True)
    return z - np.log(np.exp(z).sum(axis=-1, keepdims=True))


def fuse(features: NDArray[Any], top_share: float) -> NDArray[np.float32]:
    """T x C x 1 x W frame features -> 1 x 2C x 1 x W, as the networks were trained.

    Per channel and column: the mean over the frames and the mean of the strongest ``top_share`` of them.
    """
    top = max(1, math.ceil(top_share * len(features)))
    strongest = np.sort(features, axis=0)[-top:].mean(axis=0)
    fused = np.concatenate([features.mean(axis=0), strongest], axis=0)
    return fused[None].astype(np.float32)


def best_path(log_probs: LogProbs, charset: str) -> str:
    """CTC best path of one network: W x classes -> text (repeats merged, blanks dropped)."""
    text: list[str] = []
    last = BLANK
    for cls in log_probs.argmax(axis=1).tolist():
        if cls not in (BLANK, last):
            text.append(charset[cls - 1])
        last = cls
    return "".join(text)


def ctc_log_likelihood(log_probs: LogProbs, text: str, charset: str) -> float:
    """The log-probability of ``text`` under one network's W x classes log-probabilities.

    Every way of placing the letters over the columns counts (the CTC forward pass), so two
    networks that put a letter's peak in different columns can still be compared on the same text.
    """
    labels = [BLANK]
    for ch in text:
        labels += [1 + charset.index(ch), BLANK]
    states = np.array(labels)
    # A letter may be entered straight from the letter before it, unless the two are the same.
    skip_ok = np.zeros(len(states), bool)
    skip_ok[2:] = (states[2:] != BLANK) & (states[2:] != states[:-2])
    alpha = np.full(len(states), -np.inf)
    alpha[:2] = log_probs[0, states[:2]]
    for column in log_probs[1:]:
        step = np.full_like(alpha, -np.inf)
        step[1:] = alpha[:-1]
        skip = np.full_like(alpha, -np.inf)
        skip[2:] = np.where(skip_ok[2:], alpha[:-2], -np.inf)
        alpha = np.logaddexp(np.logaddexp(alpha, step), skip) + column[states]
    return float(np.logaddexp.reduce(alpha[-2:]))


def prefix_beam(log_probs: LogProbs, charset: str, width: int = BEAM_WIDTH) -> list[str]:
    """CTC prefix beam search of one network: its ``width`` likeliest texts, likeliest first."""
    beams: Beams = {"": (0.0, -np.inf)}
    for column in log_probs:
        tried = [int(k) for k in np.argsort(-column)[:BEAM_LETTERS] if k != BLANK and column[k] > BEAM_FLOOR]
        grown: Beams = {}
        for text, (ends_blank, ends_letter) in beams.items():
            _grow(grown, text, ends_blank, ends_letter, column, tried, charset)
        ranked = sorted(grown.items(), key=lambda item: -np.logaddexp(*item[1]))
        beams = dict(ranked[:width])
    return list(beams)


def _grow(
    grown: Beams, text: str, ends_blank: Any, ends_letter: Any, column: NDArray[Any], tried: list[int], charset: str
) -> None:
    """Every way ``text`` goes on through one more column, added into ``grown``."""
    total = np.logaddexp(ends_blank, ends_letter)
    _add_path(grown, text, total + column[BLANK], -np.inf)
    for k in tried:
        ch = charset[k - 1]
        if text and text[-1] == ch:
            _add_path(grown, text, -np.inf, ends_letter + column[k])  # the same letter held on
            _add_path(grown, text + ch, -np.inf, ends_blank + column[k])  # a double letter needs a blank between
        else:
            _add_path(grown, text + ch, -np.inf, total + column[k])


def _add_path(grown: Beams, text: str, ends_blank: Any, ends_letter: Any) -> None:
    old_blank, old_letter = grown.get(text, (-np.inf, -np.inf))
    grown[text] = (np.logaddexp(old_blank, ends_blank), np.logaddexp(old_letter, ends_letter))
