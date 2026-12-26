"""The watch-only check: the agent beside a farming legacy bot, compared with it (``docs/plans/agent.md``, M1).

It runs on the game machine, from the bundle: ``python -m maple_agent.watch_check``. It only reads
the legacy bot's status page, starts the agent as a child that cannot send input, ends it as soon as
the legacy bot would suffer, and writes what it found where that page serves it.
"""

from .compare import Comparison, compare
from .guard import Floors, Guard
from .options import Options
from .runner import WatchCheck

__all__ = ["Comparison", "Floors", "Guard", "Options", "WatchCheck", "compare"]
