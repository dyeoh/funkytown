"""The game's NPC and monster names, as a guide for reading the Lie Detector captcha.

Every known captcha answer (31 of 31, MSEA 2026-12) is a piece of an NPC or
monster name with the spaces taken out and any symbols kept: Pac Pinky ->
``PacPin``, Orange Mushroom -> ``angeM``, Dave & Iris -> ``Dave&Ir``. 28 lie
inside one name; 3 run across two names side by side, the second one from its
start: Airu + Sl(y), Biner + Ba..., Mr.Du + Boogi(e). The game ignores case.

The list comes from the game's own strings (tools/make_captcha_names.py, rerun
after a game patch): one name per line, whitespace removed, ASCII only.
"""

import os
from collections import Counter

NAMES_FILE = os.path.join(os.path.dirname(__file__), '../../assets/detection/lie_detector/captcha_clip/names.txt')

# NameList.kind
PIECE = 'piece'   # inside one name
JOIN = 'join'     # the end of one name, then the start of another


def letters_of(text):
    """The ASCII letters of TEXT, lower case: how a name is compared with a reading."""
    return ''.join(ch for ch in text if ch.isascii() and ch.isalpha()).lower()


class NameList:
    """Lookups of readings in the names (letters only, any case)."""

    def __init__(self, names):
        self._names = [name for name in names if letters_of(name)]
        self._plain = [letters_of(name) for name in self._names]
        # One string to search: a piece never runs over a line break.
        self._blob = '\n'.join(self._plain)
        self._ends = {plain[k:] for plain in self._plain for k in range(len(plain))}
        self._starts = {plain[:k] for plain in self._plain for k in range(1, len(plain) + 1)}

    @classmethod
    def load(cls, path=NAMES_FILE):
        """The list in PATH, or None if the file is missing or empty."""
        if not os.path.exists(path):
            return None
        with open(path, encoding='utf-8') as handle:
            names = [line.strip() for line in handle]
        loaded = cls(names)
        if not loaded._names:
            return None
        return loaded

    def __len__(self):
        return len(self._names)

    def kind(self, text):
        """PIECE, JOIN or None for a reading (letters only)."""
        plain = text.lower()
        if not plain:
            return None
        if plain in self._blob:
            return PIECE
        for cut in range(1, len(plain)):
            if plain[:cut] in self._ends and plain[cut:] in self._starts:
                return JOIN
        return None

    def spelling(self, text):
        """What to type for the reading TEXT: TEXT itself, or the names' form of it with symbols.

        A symbol is put back only when every name that holds the piece has one there: ``rDoo``
        and ``MYMap`` passed as typed although other names would have given ``rDo'o`` (Summer
        Do'oul) and ``MY]Map`` ([MY] Maple Firecracker). ``Dave&Ir`` has only Dave & Iris."""
        forms = self._forms(text.lower())
        if not forms or any(form.isalpha() for form in forms):
            return text
        return forms.most_common(1)[0][0]

    def _forms(self, plain):
        """{the names' spelling of the letters PLAIN, symbols included: how many times}."""
        forms = Counter()
        if not plain:
            return forms
        for name, name_plain in zip(self._names, self._plain):
            start = name_plain.find(plain)
            if start < 0:
                continue
            at = [i for i, ch in enumerate(name) if ch.isascii() and ch.isalpha()]
            while start >= 0:
                forms[name[at[start]:at[start + len(plain) - 1] + 1]] += 1
                start = name_plain.find(plain, start + 1)
        return forms
