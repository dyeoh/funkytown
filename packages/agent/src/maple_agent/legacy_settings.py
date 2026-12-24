"""Today's settings of a legacy bot, read into typed values. Its folder is never written to.

The file is ``.settings/config.json`` in the bot's folder. What the agent has no use for is left
out, and so is what is secret or private there: the Twilio account, its token and the two phone
numbers stand in that file in clear, and are not taken over into memory that something may show
(ADR-0006).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any

from maple_core.errors import SettingsError, error_kind
from maple_core.timing import SYSTEM_CLOCK, Clock, Deadline, sleep
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StrictBool,
    ValidationError,
    field_serializer,
)

CONFIG = Path(".settings", "config.json")
REWRITE_WAIT_S = 1.0  # the legacy bot empties the file and writes it anew: a half-written one is read again
REWRITE_POLL_S = 0.05


class LegacyPart(BaseModel):
    """A part of the file. What is not named here is ignored: the legacy bot owns the format."""

    model_config = ConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)


class LegacyPreset(LegacyPart):
    """One character: its command book and its routine, by their file names without the ending."""

    command_book: str | None = None
    routine: str | None = None
    auto_ardent: StrictBool = False


class LegacyNotifications(LegacyPart):
    """Whether to send texts, and for whom. Not the account they are sent with."""

    sms_enabled: StrictBool = False
    char_name: SecretStr = Field(default=SecretStr(""), repr=False, exclude=True)
    """Private. No dump, text or log line of the settings has it: ``char_name.get_secret_value()`` gives it."""


class LegacyLieDetector(LegacyPart):
    """The Lie Detector's switches, with the legacy bot's defaults.

    Real booleans only. The legacy bot goes by a value's truth, so that ``"false"`` is on there; here it is an error.
    """

    name_list: StrictBool = True
    paths_tracker: StrictBool = True
    text_check: StrictBool = False


class LegacySettings(LegacyPart):
    """What the agent takes from a legacy bot's settings."""

    presets: Annotated[Mapping[str, LegacyPreset | None], AfterValidator(MappingProxyType)] = Field(
        default_factory=lambda: MappingProxyType[str, LegacyPreset | None]({})
    )
    notifications: LegacyNotifications = LegacyNotifications()
    lie_detector: LegacyLieDetector = LegacyLieDetector()

    @field_serializer("presets")
    def _presets(self, presets: Mapping[str, LegacyPreset | None]) -> dict[str, LegacyPreset | None]:
        return dict(presets)  # pydantic writes no read-only mapping


KNOWN_NAMES = frozenset(
    name
    for part in (LegacySettings, LegacyPreset, LegacyNotifications, LegacyLieDetector)
    for name in part.model_fields
)


def read_legacy_settings(folder: Path, clock: Clock = SYSTEM_CLOCK) -> LegacySettings:
    """The settings of the legacy bot in ``folder``. Raises ``SettingsError``, which repeats no value of the file."""
    path = folder / CONFIG
    try:
        return LegacySettings.model_validate(_read_json(path, Deadline.after(REWRITE_WAIT_S, clock)))
    except ValidationError as exc:
        errors = exc.errors(include_url=False, include_input=False, include_context=False)
        problems = "; ".join(f"{_where(error['loc'])}: {error['msg']}" for error in errors)
        raise SettingsError(f"legacy settings {path}: {problems}") from None


def _where(location: tuple[int | str, ...]) -> str:
    """The place in the file by our own names. Any other key is the file's, and stays there."""
    return ".".join(part if part in KNOWN_NAMES else "*" for part in map(str, location))


def _read_json(path: Path, deadline: Deadline) -> Any:
    """The file's content. While the legacy bot writes it, it may be cut short, locked or not there for a moment."""
    while True:
        try:
            return json.loads(path.read_bytes())
        except (PermissionError, FileNotFoundError) as exc:
            problem = f"cannot be read: {error_kind(exc)}"
        except OSError as exc:
            raise SettingsError(f"legacy settings {path} cannot be read: {error_kind(exc)}") from None
        except ValueError:  # its text quotes the file
            problem = "are not valid JSON"
        if deadline.expired:
            raise SettingsError(f"legacy settings {path} {problem}")
        sleep(REWRITE_POLL_S, clock=deadline.clock)
