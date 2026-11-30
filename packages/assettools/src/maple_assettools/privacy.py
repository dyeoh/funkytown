"""What a frame taken from a bot may show before it is written to disk.

Shared by ``capture`` (still frames) and ``record`` (video). Two rules:

* Only the in-game states may be kept (an allowlist: a state this module does
  not know, a new one or "unknown", fails closed). Bot states without a game
  window make the status server fall back to the desktop (the bot GUI and its
  settings), and the login / character-select states show the ID, password
  and 2nd-password screens.
* The 2nd-password dialog also opens in game (Character Switch, storage) while
  the bot is Idle, so frames are checked for the dialog itself as well.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

# Bot states with no game window: /screenshot then shows the desktop.
# (BotState values: src/common/bot_state.py)
NO_GAME_STATES = frozenset({"client closed", "patching", "launching"})
# Login screens: account ID/password and the 2nd-password keypad are typed here
# ("Client Launched" is the window before the bot has named the screen: login).
LOGIN_STATES = frozenset({"client launched", "login", "channelselect", "characterselect"})
# In-game states (the character on a map or in the Cash Shop): the only ones kept.
IN_GAME_STATES = frozenset({"idle", "enabled", "ardent", "in cash shop", "reviving", "changing channels"})
# The "PASSWORD" title of the 2nd-password dialog (in game it shows while Idle),
# from the repository root whatever the working directory.
PIN_HEADER_PATH = Path(__file__).resolve().parents[4] / "assets" / "pin" / "header.png"
PIN_HEADER_MIN_SCORE = 0.8  # the title matches at 0.99 on the live dialog
# The title was cut from the reference client; other frame sizes are scaled to it first.
REFERENCE_SIZE = (1366, 768)


def has_game_window(state: str) -> bool:
    """False for bot states in which /screenshot would show the desktop, not the game."""
    return _norm(state) not in NO_GAME_STATES


def state_is_private(state: str, *, include_login: bool = False) -> bool:
    """True unless STATE is a known in-game state (or, with INCLUDE_LOGIN, a login screen)."""
    norm = _norm(state)
    if norm in IN_GAME_STATES:
        return False
    return not (include_login and norm in LOGIN_STATES)


@dataclass
class PinDialogGuard:
    """Spots the 2nd-password dialog in a frame by its title."""

    header: np.ndarray | None

    @classmethod
    def load(cls, path: Path = PIN_HEADER_PATH) -> PinDialogGuard:
        """Guard using the dialog title at PATH (fails closed: a missing file raises)."""
        header = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if header is None:
            raise FileNotFoundError(f"2nd-password dialog title not found: {path}")
        return cls(header)

    def shows_pin_dialog(self, frame: np.ndarray) -> bool:
        """True if the 2nd-password dialog is on screen."""
        if self.header is None:
            return False
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame  # noqa: PLR2004
        if (gray.shape[1], gray.shape[0]) != REFERENCE_SIZE:
            gray = cv2.resize(gray, REFERENCE_SIZE, interpolation=cv2.INTER_AREA)
        if gray.shape[0] < self.header.shape[0] or gray.shape[1] < self.header.shape[1]:
            return False
        score = float(cv2.matchTemplate(gray, self.header, cv2.TM_CCOEFF_NORMED).max())
        return score >= PIN_HEADER_MIN_SCORE


def _norm(state: str) -> str:
    return state.strip().lower()
