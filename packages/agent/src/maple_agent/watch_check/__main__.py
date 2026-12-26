"""``python -m maple_agent.watch_check``, which the bundle's ``run-watch-check.cmd`` starts."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from maple_core.errors import SettingsError, WaitTimeoutError
from maple_core.file_lock import file_lock
from maple_core.timing import Deadline

from ..folders import data_folder
from .http_page import Address
from .options import LEGACY_ADDRESS, OUT, Options
from .runner import CUT_SHORT, WatchCheck

MAX_MINUTES = 240.0
LOCK_FILE = "watch_check.lock"
LOCK_WAIT_S = 1.0


def options_of(argv: Sequence[str] | None = None) -> Options:
    """The command line. Without one it is the whole check on a game machine."""
    parser = argparse.ArgumentParser(
        prog="python -m maple_agent.watch_check", description="The agent beside the farming legacy bot, watch-only."
    )
    parser.add_argument("--minutes", type=float, default=60.0, help="how long both run together (default 60)")
    parser.add_argument("--out", type=Path, default=OUT, help="where the results go: a folder the status page serves")
    parser.add_argument("--data-dir", type=Path, help="the agent's data folder (default: its own)")
    parser.add_argument("--legacy-port", type=int, default=LEGACY_ADDRESS.port, help="of the legacy status page")
    parser.add_argument("--agent-port", type=int, default=Options().agent_port, help="0: one the system chooses")
    parser.add_argument("--replay", type=Path, metavar="FOLDER", help="a trial: play this recording to the agent")
    args = parser.parse_args(argv)
    if not 0 < args.minutes <= MAX_MINUTES:
        parser.error(f"--minutes must be over 0 and at most {MAX_MINUTES:.0f}")
    return Options(
        minutes=args.minutes,
        legacy=Address(LEGACY_ADDRESS.host, args.legacy_port),
        agent_port=args.agent_port,
        data_dir=args.data_dir,
        out=args.out,
        replay=args.replay,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the check, one at a time. The codes are ``WatchCheck.run``'s."""
    options = options_of(argv)
    try:
        lock = data_folder(options.data_dir).root / LOCK_FILE
        with file_lock(lock, Deadline.after(LOCK_WAIT_S)):  # before any file of a running check is touched
            return WatchCheck(options).run()
    except WaitTimeoutError:
        why = "another check is running: look for its window"
    except SettingsError as exc:
        why = str(exc)
    except OSError as exc:
        why = f"the results cannot be written to {options.out} ({type(exc).__name__})"
    sys.stderr.write(f"Nothing was run: {why}\n")
    return CUT_SHORT


if __name__ == "__main__":
    raise SystemExit(main())
