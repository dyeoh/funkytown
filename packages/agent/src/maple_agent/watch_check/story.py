"""What the check says while it runs, and the files it leaves for the status page to serve."""

from __future__ import annotations

import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from maple_core.timing import SYSTEM_CLOCK, Clock, sleep

RUN_LOG = "watch_run.log"
SUMMARY = "watch_summary.json"
AGENT_LOG = "watch_agent.log"
FULL_LOG = "watch_check.log"  # in the agent's data folder, with everything
TRIES = 5  # the status page may be reading the file that is to be written
TRY_AGAIN_S = 0.2


class Story:
    """Says each step, with its time.

    ``say`` is for everybody: the window, the file that is served without a password, and the full log. Its
    text is the check's own words and holds no path, no text of an error and nothing that somebody else
    wrote. ``show`` leaves the served file out, and ``note`` the window too.

    Raises ``OSError`` when one of the two folders cannot be made or written.
    """

    def __init__(self, served: Path, private: Path, now: Callable[[], datetime], clock: Clock = SYSTEM_CLOCK) -> None:
        self.folder = served
        self.full_log = private / FULL_LOG
        self._now = now
        self._clock = clock
        served.mkdir(exist_ok=True)  # not its parents: where they are missing there is no legacy bot
        for name in (RUN_LOG, SUMMARY, AGENT_LOG):  # an earlier check's must not pass for this one's
            (served / name).unlink(missing_ok=True)
        private.mkdir(parents=True, exist_ok=True)
        self.full_log.write_text("", encoding="utf-8")

    def say(self, text: str) -> None:
        """One line for everybody. It is in the files at once: the window may be closed at any moment."""
        self._append(self.folder / RUN_LOG, text)
        self.show(text)

    def show(self, text: str) -> None:
        """One line for the window and the full log."""
        sys.stdout.write(f"[{self._now():%H:%M:%S}] {text}\n".encode("ascii", "replace").decode())
        sys.stdout.flush()
        self.note(text)

    def note(self, text: str) -> None:
        """One line, or several, for the full log only."""
        self._append(self.full_log, text)

    def _append(self, path: Path, text: str) -> None:
        now = self._now().isoformat(timespec="milliseconds")
        lines = "".join(f"[{now}] {line}\n" for line in text.splitlines())

        def append() -> None:
            with path.open("a", encoding="utf-8", newline="\n") as file:
                file.write(lines)

        self._patiently(append)  # a line that cannot be written must not end the check

    def serve(self, name: str, text: str) -> None:
        """Write one file whole: whoever reads it gets the old one or the new one."""
        target, made = self.folder / name, self.folder / f"{name}.tmp"

        def replace() -> None:
            made.write_text(text, encoding="utf-8", newline="\n")
            made.replace(target)

        if not self._patiently(replace):
            self.note(f"{name} could not be written: it is in use")
            self._patiently(lambda: made.unlink(missing_ok=True))

    def _patiently(self, act: Callable[[], None]) -> bool:
        """Do it, a few times when somebody has the file open. False when it could not be done."""
        for _ in range(TRIES):
            try:
                act()
            except OSError:
                sleep(TRY_AGAIN_S, clock=self._clock)
            else:
                return True
        return False
