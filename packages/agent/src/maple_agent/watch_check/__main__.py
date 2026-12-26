"""``python -m maple_agent.watch_check``, which the bundle's ``run-watch-check.cmd`` starts."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from .http_page import Address
from .runner import LEGACY_ADDRESS, MAX_MINUTES, OUT, Options, WatchCheck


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
    """Run the check. 0 when it ran to its end, 1 when it was cut short."""
    options = options_of(argv)
    try:
        check = WatchCheck(options)
    except OSError as exc:
        sys.stderr.write(f"nothing was run: the results cannot be written to {options.out} ({type(exc).__name__})\n")
        return 1
    return check.run()


if __name__ == "__main__":
    raise SystemExit(main())
