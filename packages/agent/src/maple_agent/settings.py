"""The agent's settings: typed, frozen, and read once when it starts."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Literal

from maple_core.errors import SettingsError
from maple_core.settings import env_overrides, read_toml, settings_from
from maple_vision.capture.window import GAME_TITLE
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .api import ApiSettings

ENV_PREFIX = "MAPLE_AGENT_"
WATCH_ONLY = "watch_only"


class Section(BaseModel):
    """A part of the settings. An unknown name is an error, and no error repeats a value (ADR-0006)."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class CaptureSection(Section):
    """What is captured."""

    window_title: Annotated[str, Field(min_length=1, max_length=128)] = GAME_TITLE


class LoggingSection(Section):
    """What is logged. Where to is fixed: the console and the data folder's log file."""

    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"


class WatchersSection(Section):
    """Which watchers look. Each has the name of its ``Plan`` (``maple_agent.watch.plans``)."""

    death: StrictBool = True
    max_meso: StrictBool = True
    entry_notice: StrictBool = True
    text_panel: StrictBool = True
    minigames: StrictBool = True
    room_of_truth: StrictBool = True
    rune: StrictBool = True
    lost_game: StrictBool = True

    def looks(self, watcher: str) -> bool:
        """True when ``watcher`` is switched on. A name that is no setting is an error in the agent's own code."""
        return bool(self.model_dump()[watcher])


class AgentSettings(Section):
    """Everything that can be set about the agent. Secrets are references (ADR-0006)."""

    watch_only: StrictBool = True
    """While it is on the agent can send no input at all. Only the settings file can turn it off."""
    api: ApiSettings = ApiSettings()
    image_threads: Annotated[int, Field(ge=1, le=64)] | None = None
    """How many threads OpenCV may use for one picture; None leaves it to OpenCV, which takes every core. A variable
    of OpenCV's own does not do it: ``OPENCV_FOR_THREADS_NUM`` is not read by its Windows builds (2026-12-27)."""
    capture: CaptureSection = CaptureSection()
    logging: LoggingSection = LoggingSection()
    watchers: WatchersSection = WatchersSection()


def load_agent_settings(file: Path, environ: Mapping[str, str] | None = None) -> AgentSettings:
    """The settings of ``file`` (none is as an empty one), overridden by ``MAPLE_AGENT_<PART>__<NAME>`` variables.

    ``watch_only`` is the exception: a variable may turn it on but not off, because one that was left
    behind in some shell must not be what lets the agent press keys.
    """
    written = read_toml(file)  # once: the check below must be about what was used
    settings = settings_from(AgentSettings, written, env_overrides(ENV_PREFIX, environ))
    if not settings.watch_only and written.get(WATCH_ONLY) is not False:
        raise SettingsError(f"{WATCH_ONLY} can be turned off only in the settings file {file}")
    return settings
