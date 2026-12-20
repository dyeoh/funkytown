"""The game's NPC and monster names for the Lie Detector captcha: an adapter over
maple_solver.captcha.names (ADR-0009).

Every known captcha answer is a piece of an NPC or monster name, or of two side by
side; maple_solver weighs the readings by them. This module keeps the names legacy
uses: where the list is (``NAMES_FILE``, written by tools/make_captcha_names.py, rerun
after a game patch), ``letters_of``, ``PIECE`` and ``JOIN``, and ``load_names``.
"""

import os
from pathlib import Path

from maple_solver.captcha.names import NameKind, NameList, letters_of, read_name_list

NAMES_FILE = os.path.join(os.path.dirname(__file__), '../../assets/detection/lie_detector/captcha_clip/names.txt')

# NameList.kind
PIECE = NameKind.PIECE   # inside one name
JOIN = NameKind.JOIN     # the end of one name, then the start of another

__all__ = ['JOIN', 'NAMES_FILE', 'PIECE', 'NameList', 'letters_of', 'load_names']


def load_names(path=None):
    """The list in PATH (default NAMES_FILE), or None if the file is missing or empty."""
    return read_name_list(Path(NAMES_FILE if path is None else path))
