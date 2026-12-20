"""Which answer to type, and the key (with or without Shift) for each of its characters.

The captcha reader gives two answers (``maple_solver.captcha``): the networks' vote and the
answer with the game's NPC and monster names weighed in. The names' answer is typed when the
caller wants it (the legacy setting ``lie_detector.name_list``, on unless it says false: the
owner's word, 2026-12-18; logged on the VMs first, the names were right on 5 of 5 readings and
the vote on 4: it typed 'lmpe' for 'Impe', capital I and small L look alike to the networks),
there is one, and every character of it has a key. Otherwise the vote is typed.

Keys are named as the input layer names them ('a', '7', '-'); nothing here sends them.
Ported from the legacy ``src/game/lie_detector.py``.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import NamedTuple, Protocol

# Symbols of the names typed with Shift (US layout): the key under each. The others (' . - / [ ]
# \ , ; = `) are keys of their own, like digits and letters.
SHIFTED_SYMBOLS = MappingProxyType(
    {
        "!": "1",
        "%": "5",
        "&": "7",
        "*": "8",
        "(": "9",
        ")": "0",
        "_": "-",
        "+": "=",
        ":": ";",
        "<": ",",
        ">": ".",
        "?": "/",
        '"': "'",
    }
)
PLAIN_SYMBOLS = frozenset("'.-/[]\\,;=`")


class Answers(Protocol):
    """The two answers of a reading (the captcha reader's ``CaptchaReading``, or legacy's ``Reading``)."""

    @property
    def answer(self) -> str:
        """The networks' vote."""
        ...

    @property
    def listed(self) -> str:
        """The answer with the names weighed in ('' without a name list)."""
        ...


class KeyStroke(NamedTuple):
    """The key that types a character, and whether Shift is held for it."""

    key: str
    shift: bool


def key_of(ch: str) -> KeyStroke | None:
    """The key (and Shift) that types ``ch``, or None when there is no key for it."""
    if ch.isascii() and ch.isalpha():
        return KeyStroke(ch.lower(), ch.isupper())
    if (ch.isascii() and ch.isdigit()) or ch in PLAIN_SYMBOLS:
        return KeyStroke(ch, False)
    if ch in SHIFTED_SYMBOLS:
        return KeyStroke(SHIFTED_SYMBOLS[ch], True)
    return None


def answer_to_type(reading: Answers, *, use_names: bool) -> str:
    """The answer to type: the one with the names weighed in, or the vote.

    The vote when ``use_names`` is off, there is no answer with the names, or it holds a
    character that has no key.
    """
    if not use_names:
        return reading.answer
    if not reading.listed or not all(key_of(ch) for ch in reading.listed):
        return reading.answer
    return reading.listed
