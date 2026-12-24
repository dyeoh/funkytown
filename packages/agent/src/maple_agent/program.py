"""The program: ``maple-agent``, or ``python -m maple_agent``.

It runs until somebody stops it: Ctrl+C at its console, or the ``stop`` command over the API.
"""

from __future__ import annotations

import argparse
import signal
import sys
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path

from maple_core.errors import MapleError, SettingsError, error_kind
from maple_core.logging import configure_logging, get_logger
from maple_vision.assets.registry import AssetError

from .bootstrap import Agent, Given, Outside, build_context
from .folders import DataFolder, data_folder
from .legacy_settings import LegacySettings, read_legacy_settings
from .settings import AgentSettings, load_agent_settings

log = get_logger(__name__)

FAILED = 1
LOOK_S = 0.25  # on Windows a wait hides Ctrl+C until it ends
STOP_SIGNALS = ("SIGTERM", "SIGBREAK")  # besides Ctrl+C; each system has its own


def main(argv: Sequence[str] | None = None, outside: Outside | None = None) -> int:
    """Run the agent; 0 when it was stopped, 1 when it could not start."""
    args = _parser().parse_args(argv)
    outside = outside or Outside()
    try:
        folder = data_folder(args.data_dir)
        settings, legacy = _settings(folder, args.settings, args.legacy_settings)
        folder.make()
        logs = configure_logging(settings.logging.level, folder.log_file)
    except (SettingsError, OSError) as exc:
        said = str(exc) if isinstance(exc, SettingsError) else f"the data folder cannot be used: {error_kind(exc)}"
        print(f"maple-agent did not start: {said}", file=sys.stderr)  # noqa: T201 (there is no log yet)
        return FAILED
    try:
        outside.prepare()
        agent = Agent(build_context(Given(settings, folder, logs, legacy), outside))
    except (MapleError, AssetError, OSError, ValueError, RuntimeError) as exc:  # the last: no input driver
        log.critical("agent.start_failed", detail=f"{type(exc).__name__}: {exc}")
        return FAILED
    with _ends_as_ctrl_c(STOP_SIGNALS):
        return _run(agent)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="maple-agent", description="The maple agent. Today it watches the game.")
    parser.add_argument("--data-dir", type=Path, help="its data folder (default: %%LOCALAPPDATA%%\\maple-agent)")
    parser.add_argument("--settings", type=Path, help="its settings file (default: settings.toml in the data folder)")
    parser.add_argument("--legacy-settings", type=Path, metavar="FOLDER", help="a legacy bot's folder, read only")
    return parser


def _settings(
    folder: DataFolder, file: Path | None, legacy: Path | None
) -> tuple[AgentSettings, LegacySettings | None]:
    if file is not None and not file.is_file():
        raise SettingsError(f"there is no settings file {file}")
    if legacy is not None and folder.root.resolve().is_relative_to(legacy.resolve()):
        raise SettingsError("the data folder lies in the legacy bot's folder, where the agent writes nothing")
    settings = load_agent_settings(file or folder.settings_file)
    return settings, None if legacy is None else read_legacy_settings(legacy)


def _run(agent: Agent) -> int:
    """Start the agent, wait until somebody stops it, and stop it."""
    try:
        _log_start(agent)
        agent.start()
        while not agent.context.stop.wait(LOOK_S):
            pass
    except KeyboardInterrupt:
        agent.context.stop.ask("interrupted")
    except (MapleError, RuntimeError) as exc:  # a RuntimeError: the system gives no more threads
        log.critical("agent.start_failed", detail=f"{type(exc).__name__}: {exc}")
        return FAILED
    finally:
        _stop_undisturbed(agent)
    return 0


@contextmanager
def _ends_as_ctrl_c(names: Sequence[str]) -> Generator[None]:
    """Within the block these signals raise a KeyboardInterrupt, as Ctrl+C does."""
    numbers = [getattr(signal, name) for name in names if hasattr(signal, name)]
    before = [(number, signal.signal(number, signal.default_int_handler)) for number in numbers]
    try:
        yield
    finally:
        for number, handler in before:
            signal.signal(number, handler)


def _stop_undisturbed(agent: Agent) -> None:
    """Stop the agent. It takes seconds at most, and a second Ctrl+C must not leave it half done."""
    before = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        agent.stop()
    finally:
        signal.signal(signal.SIGINT, before)


def _log_start(agent: Agent) -> None:
    context = agent.context
    settings, version, legacy = context.settings, context.version, context.legacy
    log.info(
        "agent.starting",
        data_folder=str(context.folder.root),
        watch_only=settings.watch_only,
        input_backend=context.input.info().backend.value,
        api_host=str(settings.api.bind_host),
        api_port=settings.api.port,
        version=version.version,
        commit=version.git_sha,
        deployed=version.build is not None,
        legacy_preset_count=None if legacy is None else sum(preset is not None for preset in legacy.presets.values()),
    )
