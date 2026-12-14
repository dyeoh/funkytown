"""Key names: one table for what a key is called, what the driver calls it and its Windows code.

Routines, key bindings and command books name keys in lower case
(``'page up'``, ``'f10'``, ``'a'``). ``resolve`` turns such a name, or one
of its aliases, into a ``Key``; a name that is not in the table is an error
there and then, not a key press that silently never happens.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType


class UnknownKeyError(ValueError):
    """The name is not a key this package can press."""


@dataclass(frozen=True, slots=True)
class Key:
    """One key of the keyboard."""

    name: str  # the canonical name, as routines and key bindings spell it
    driver_name: str  # the Interception package's spelling of it
    vk: int  # the Windows virtual-key code, for asking Windows whether it is down


# https://learn.microsoft.com/windows/win32/inputdev/virtual-key-codes
_CODES = (
    ("left", 0x25),
    ("up", 0x26),
    ("right", 0x27),
    ("down", 0x28),
    ("backspace", 0x08),
    ("tab", 0x09),
    ("enter", 0x0D),
    ("shift", 0x10),
    ("ctrl", 0x11),
    ("alt", 0x12),
    ("caps lock", 0x14),
    ("esc", 0x1B),
    ("space", 0x20),
    ("page up", 0x21),
    ("page down", 0x22),
    ("end", 0x23),
    ("home", 0x24),
    ("insert", 0x2D),
    ("delete", 0x2E),
    *((digit, 0x30 + index) for index, digit in enumerate("0123456789")),
    *((letter, 0x41 + index) for index, letter in enumerate("abcdefghijklmnopqrstuvwxyz")),
    *((f"f{number}", 0x6F + number) for number in range(1, 13)),
    ("num lock", 0x90),
    ("scroll lock", 0x91),
    (";", 0xBA),
    ("=", 0xBB),
    (",", 0xBC),
    ("-", 0xBD),
    (".", 0xBE),
    ("/", 0xBF),
    ("`", 0xC0),
    ("[", 0xDB),
    ("\\", 0xDC),
    ("]", 0xDD),
    ("'", 0xDE),
)

# The driver spells these without the space; every other name is spelled the same there.
# Sent as 'page up' the driver raised an error and the key was never pressed.
_DRIVER_NAMES = MappingProxyType(
    {
        "page up": "pageup",
        "page down": "pagedown",
        "caps lock": "capslock",
        "num lock": "numlock",
        "scroll lock": "scrolllock",
    }
)

# Other spellings callers use, each for one canonical name.
_ALIASES = MappingProxyType(
    {
        "escape": "esc",
        "pageup": "page up",
        "pagedown": "page down",
        "capslock": "caps lock",
        "caps": "caps lock",
        "numlock": "num lock",
        "scrolllock": "scroll lock",
        "del": "delete",
        "ins": "insert",
        "bs": "backspace",
        "return": "enter",
        "control": "ctrl",
    }
)

KEYS = MappingProxyType({name: Key(name, _DRIVER_NAMES.get(name, name), code) for name, code in _CODES})
MODIFIERS = frozenset(("shift", "ctrl", "alt"))


def canonical(name: str) -> str:
    """``name`` in lower case with an alias replaced by the name it stands for (known or not)."""
    lowered = name.lower()
    return _ALIASES.get(lowered, lowered)


def resolve(name: str) -> Key:
    """The key called ``name`` (any case, aliases accepted); raises ``UnknownKeyError``."""
    key = KEYS.get(canonical(name))
    if key is None:
        raise UnknownKeyError(f"unknown key {name!r}")
    return key


def known_keys() -> tuple[Key, ...]:
    """Every key, in table order."""
    return tuple(KEYS.values())
