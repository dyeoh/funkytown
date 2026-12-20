"""The answer typed and its keys: the names' answer when wanted and typeable, else the vote."""

from __future__ import annotations

import pytest
from maple_solver.captcha.answer import CaptchaReading
from maple_solver.lie_detector.keys import PLAIN_SYMBOLS, SHIFTED_SYMBOLS, KeyStroke, answer_to_type, key_of


@pytest.mark.parametrize(
    ("ch", "stroke"),
    [
        ("a", ("a", False)),
        ("z", ("z", False)),
        ("A", ("a", True)),
        ("I", ("i", True)),
        ("0", ("0", False)),
        ("7", ("7", False)),
        ("&", ("7", True)),
        ("!", ("1", True)),
        ('"', ("'", True)),
        ("_", ("-", True)),
        ("'", ("'", False)),
        (".", (".", False)),
        ("-", ("-", False)),
        ("\\", ("\\", False)),
        ("`", ("`", False)),
    ],
)
def test_each_character_has_its_key_and_shift(ch, stroke):
    assert key_of(ch) == KeyStroke(*stroke)


@pytest.mark.parametrize("ch", ["é", "\u2019", "\u0663", "\uff21", " ", "\n", "#", "@", "$", "^", "{", "|", "~", ""])
def test_a_character_with_no_key_has_none(ch):
    assert key_of(ch) is None


def test_every_shifted_symbol_sits_on_a_plain_key():
    for symbol, key in SHIFTED_SYMBOLS.items():
        assert key_of(symbol) == KeyStroke(key, True)
        assert key_of(key) == KeyStroke(key, False)
    assert not set(SHIFTED_SYMBOLS) & PLAIN_SYMBOLS


def _reading(vote, listed):
    return CaptchaReading(vote, 1.0, (vote,) * 3, listed)


@pytest.mark.parametrize(
    ("use_names", "listed", "typed"),
    [
        (False, "FurPu", "FurvPu"),  # off: the networks' vote, whatever the names say
        (True, "FurPu", "FurPu"),  # on: the names' answer
        (True, "", "FurvPu"),  # no name list: the vote
        (True, "Dave&Ir", "Dave&Ir"),  # symbols that have keys
        (True, "Fiancée", "FurvPu"),  # a character with no key: the vote
        (True, "Mr Du", "FurvPu"),  # a space has no key either
    ],
)
def test_the_names_answer_is_typed_only_when_wanted_and_typeable(use_names, listed, typed):
    assert answer_to_type(_reading("FurvPu", listed), use_names=use_names) == typed


def test_the_vote_is_typed_as_read_even_with_a_character_that_has_no_key():
    """Only the names' answer is checked for keys: the typer leaves such a character out."""
    assert answer_to_type(_reading("Fiancé", ""), use_names=True) == "Fiancé"
