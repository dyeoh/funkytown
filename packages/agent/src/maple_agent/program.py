"""The program: ``maple-agent``, or ``python -m maple_agent``.

It runs until somebody stops it: Ctrl+C at its console, or the ``stop`` command over the API.
"""

from __future__ import annotations

import argparse
import dataclasses
import signal
import sys
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import FrameType, TracebackType
from typing import Any, Self

from maple_core.errors import MapleError, SettingsError, error_kind
from maple_core.logging import RingBufferHandler, configure_logging, get_logger
from maple_vision.assets.registry import AssetError
from maple_vision.capture.backend import CaptureBackend
from maple_vision.capture.replay import ReplayBackend, read_index

from .bootstrap import Agent, Given, Outside, build_context, limit_image_threads
from .folders import data_folder
from .legacy_settings import read_legacy_settings
from .settings import load_agent_settings

log = get_logger(__name__)

STOPPED = 0
NOT_STARTED = 1  # 2 is argparse's, for a wrong command line
ENDED_BADLY = 3  # the bot thread died, or the stop left something behind
LOOK_S = 0.25  # how soon a signal is seen: on Windows a wait hides it until the wait ends
STOP_SIGNALS = ("SIGINT", "SIGTERM", "SIGBREAK")  # each system has its own; the last is Ctrl+Break
START_FAULTS = (MapleError, AssetError, OSError, ValueError, RuntimeError)
"""What building and starting raise for a machine that is not as it should be: a file, a thread, the input driver."""


class StopSignals:
    """Notes a stop signal, and nothing else, for as long as it is entered.

    The handler raises nothing and takes no lock, so no signal, first or second, can interrupt a
    start, a stop or the rollback of a failed start. The program looks at ``caught`` when it waits.
    """

    def __init__(self) -> None:
        self.caught = ""
        self._before: list[tuple[signal.Signals, Any]] = []

    def __enter__(self) -> Self:
        try:
            for name in STOP_SIGNALS:
                number: signal.Signals | None = getattr(signal, name, None)
                if number is not None:
                    self._before.append((number, signal.signal(number, self._note)))
        except BaseException:
            self._restore()
            raise
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None
    ) -> None:
        self._restore()

    def _note(self, number: int, _frame: FrameType | None) -> None:
        self.caught = signal.Signals(number).name

    def _restore(self) -> None:
        while self._before:
            number, handler = self._before.pop()
            signal.signal(number, signal.SIG_DFL if handler is None else handler)  # None: it was not Python's


def main(argv: Sequence[str] | None = None, outside: Outside | None = None) -> int:
    """Run the agent. 0 when it was stopped, 1 when it could not start, 3 when it ended badly."""
    args = _parser().parse_args(argv)
    try:
        given = _prepare(args)
        outside = _replaying(outside or Outside(), given, args.replay)
    except SettingsError as exc:
        print(f"maple-agent did not start: {exc}", file=sys.stderr)  # noqa: T201 (there is no log yet)
        return NOT_STARTED
    try:
        with StopSignals() as signals:
            outside.prepare()
            image_threads = limit_image_threads(given.settings.image_threads)
            agent = Agent(build_context(given, outside))
            _log_start(agent, image_threads)
            agent.start()
            return _run(agent, signals)
    except START_FAULTS as exc:
        log.critical("agent.start_failed", detail=f"{type(exc).__name__}: {exc}")
        return NOT_STARTED


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="maple-agent", description="The maple agent. Today it watches the game.")
    parser.add_argument("--data-dir", type=Path, help="its data folder (default: %%LOCALAPPDATA%%\\maple-agent)")
    parser.add_argument("--settings", type=Path, help="its settings file (default: settings.toml in the data folder)")
    parser.add_argument("--legacy-settings", type=Path, metavar="FOLDER", help="a legacy bot's folder, read only")
    parser.add_argument(
        "--replay", type=Path, metavar="FOLDER", help="play this recording, over and over, in place of the game"
    )
    return parser


def _replaying(outside: Outside, given: Given, recording: Path | None) -> Outside:
    """``outside`` with ``recording`` for a game, when one is named. Nothing of the desktop is looked at then."""
    if recording is None:
        return outside
    if not given.settings.watch_only:
        raise SettingsError("a recording is played only to an agent that is watch-only")
    try:
        read_index(recording)
    except (OSError, ValueError) as exc:
        raise SettingsError(f"the recording cannot be played: {exc}") from None

    def play(_title: str) -> CaptureBackend:
        return ReplayBackend(recording)

    return dataclasses.replace(outside, open_capture=play, open_desktop=lambda: None)


def _prepare(args: argparse.Namespace) -> Given:
    """The settings read and the log opened. A ``SettingsError`` says what is wrong, and nothing was made then."""
    folder = data_folder(args.data_dir)
    file: Path = args.settings or folder.settings_file
    legacy_folder: Path | None = args.legacy_settings
    with _said_as(f"the settings file {file} cannot be read"):
        if args.settings is not None and not file.is_file():
            raise SettingsError(f"there is no settings file {file}")
        settings = load_agent_settings(file)
    if legacy_folder is not None and folder.root.resolve().is_relative_to(legacy_folder.resolve()):
        raise SettingsError("the data folder lies in the legacy bot's folder, where the agent writes nothing")
    legacy = None if legacy_folder is None else read_legacy_settings(legacy_folder)
    with _said_as(f"the data folder {folder.root} cannot be made"):
        folder.make()
    with _said_as(f"the log file {folder.log_file} cannot be opened"):
        logs: RingBufferHandler = configure_logging(settings.logging.level, folder.log_file)
    return Given(settings, folder, logs, legacy)


@contextmanager
def _said_as(what: str) -> Generator[None]:
    """An ``OSError`` in the block becomes a ``SettingsError`` that says what could not be done."""
    try:
        yield
    except OSError as exc:
        raise SettingsError(f"{what}: {error_kind(exc)}") from None


def _run(agent: Agent, signals: StopSignals) -> int:
    """Wait until somebody stops the started agent, and stop it."""
    stop = agent.context.stop
    try:
        while not signals.caught and not stop.wait(LOOK_S):
            pass
        if signals.caught:
            stop.ask(f"signal {signals.caught}")
    finally:
        clean = agent.stop()
    return STOPPED if clean and not stop.failed else ENDED_BADLY


def _log_start(agent: Agent, image_threads: int) -> None:
    context = agent.context
    settings, version, legacy = context.settings, context.version, context.legacy
    log.info(
        "agent.starting",
        data_folder=str(context.folder.root),
        watch_only=settings.watch_only,
        input_backend=context.input.info().backend.value,
        api_host=str(settings.api.bind_host),
        api_port=settings.api.port,
        image_threads=image_threads,
        version=version.version,
        commit=version.git_sha,
        deployed=version.build is not None,
        legacy_preset_count=None if legacy is None else sum(preset is not None for preset in legacy.presets.values()),
    )
