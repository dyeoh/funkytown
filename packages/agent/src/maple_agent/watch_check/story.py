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
TRIES = 5  # the status page may be reading the file that is to be replaced
TRY_AGAIN_S = 0.2


class Story:
    """Says each step in the window and in ``watch_run.log``, with its time.

    Raises ``OSError`` when ``folder`` cannot be made or written.
    """

    def __init__(self, folder: Path, now: Callable[[], datetime], clock: Clock = SYSTEM_CLOCK) -> None:
        self.folder = folder
        self._now = now
        self._clock = clock
        folder.mkdir(exist_ok=True)  # not its parents: where they are missing there is no legacy bot
        for name in (RUN_LOG, SUMMARY, AGENT_LOG):  # an earlier check's must not pass for this one's
            (folder / name).unlink(missing_ok=True)

    def say(self, text: str) -> None:
        """One line. It is in the file at once: the window may be closed at any moment."""
        now = self._now()
        sys.stdout.write(f"[{now:%H:%M:%S}] {text}\n".encode("ascii", "replace").decode())
        sys.stdout.flush()
        self.note(text)

    def note(self, text: str) -> None:
        """One line, or several, for the file only."""
        with (self.folder / RUN_LOG).open("a", encoding="utf-8", newline="\n") as file:
            file.writelines(
                f"[{self._now().isoformat(timespec='milliseconds')}] {line}\n" for line in text.splitlines()
            )

    def serve(self, name: str, text: str) -> None:
        """Write one file whole: whoever reads it gets the old one or the new one."""
        target, made = self.folder / name, self.folder / f"{name}.tmp"
        made.write_text(text, encoding="utf-8", newline="\n")
        for _ in range(TRIES):
            try:
                made.replace(target)
            except PermissionError:
                sleep(TRY_AGAIN_S, clock=self._clock)
            else:
                return
        self.note(f"{name} could not be replaced: it is being read")
