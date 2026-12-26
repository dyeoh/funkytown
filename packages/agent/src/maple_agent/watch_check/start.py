"""How the agent is started: from a bundle that is whole, with only the variables that it needs."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from dataclasses import dataclass
from ipaddress import IPv4Address
from pathlib import Path
from typing import TYPE_CHECKING

from maple_contracts.common import BuildStamp
from maple_core.errors import SettingsError
from maple_core.secrets import parse_ref
from maple_core.settings import child_environment, env_text

from ..api.settings import LOOPBACK
from ..bundle import BundleError, needed_assets, problems, read_sealed
from ..folders import ASSETS, DataFolder, data_folder
from ..settings import ENV_PREFIX, AgentSettings, load_agent_settings
from .child import Child, Job
from .errors import CheckAbortedError
from .http_page import Address
from .ports import free_port, somebody_listens

if TYPE_CHECKING:
    from .options import Options

IMAGE_THREADS = 1  # one look runs at a time: more threads would only take cores from the game and the legacy bot
LIBRARY_THREADS = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
PASSED_ON = (  # everything else stays behind, so that no forgotten variable changes what the agent does
    *("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR"),  # Windows' own libraries, sockets and the encryption of the token
    *(
        "LOCALAPPDATA",
        "APPDATA",
        "USERPROFILE",
        "PROGRAMDATA",
    ),  # the data folder, and where Windows keeps the user's key
    *("TEMP", "TMP"),
    *("NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE"),  # numpy and OpenCV choose their code by them
)
CODE = ("python/python", "python/vcruntime", "python/Lib/site-packages/maple_")  # looked at again before the start


@dataclass(frozen=True, slots=True)
class ChildPlan:
    """How the agent is started."""

    command: Sequence[str]
    environment: dict[str, str]
    folder: DataFolder
    settings: AgentSettings
    address: Address


def checked_bundle(root: Path) -> BuildStamp:
    """The stamp of the bundle in ``root``, when every file of it is as it was built."""
    wrong = problems(root)
    if wrong:
        raise CheckAbortedError(f"the bundle is not whole: {len(wrong)} files or more are wrong", "\n".join(wrong))
    try:
        needed_assets(root / ASSETS)
        return read_sealed(root)[0]
    except BundleError as exc:
        raise CheckAbortedError("the bundle's assets are not complete", str(exc)) from None


def check_again(root: Path, stamp: BuildStamp) -> None:
    """Right before the start, minutes after the whole check: the stamp, the interpreter and our own code."""
    wrong = problems(root, CODE)
    if wrong or read_sealed(root)[0] != stamp:
        raise CheckAbortedError("the bundle was changed since it was checked", "\n".join(wrong))


def plan_child(options: Options) -> ChildPlan:
    """The agent's command and environment. The variables win over its settings file, whatever that says."""
    port = options.agent_port or free_port()
    if somebody_listens(Address(LOOPBACK, port)):
        raise CheckAbortedError(f"something listens on port {port} already: an agent that was left behind?")
    folder = data_folder(options.data_dir)
    changes = {
        f"{ENV_PREFIX}WATCH_ONLY": "true",
        f"{ENV_PREFIX}API__BIND_HOST": LOOPBACK,
        f"{ENV_PREFIX}API__PORT": str(port),
        f"{ENV_PREFIX}IMAGE_THREADS": str(IMAGE_THREADS),
        **dict.fromkeys(LIBRARY_THREADS, "1"),
    }
    environment = child_environment(PASSED_ON, changes)
    try:
        settings = load_agent_settings(folder.settings_file, environment)
    except SettingsError as exc:
        raise CheckAbortedError("the agent's settings file cannot be used", str(exc)) from None
    if not settings.watch_only or settings.api.bind_host != IPv4Address(LOOPBACK) or settings.api.port != port:
        raise CheckAbortedError("the agent's settings do not come out as watch-only on this machine alone")
    scheme, name = parse_ref(settings.api.token)
    if scheme == "env" and (token := env_text(name)) is not None:
        environment[name] = token  # the settings file keeps the token in this one variable
    # -I: no PYTHON* variable, no user folder and no current folder. The agent's own variables still arrive.
    command = [sys.executable, "-I", "-B", "-m", "maple_agent", "--data-dir", str(folder.root)]
    if options.replay is not None:
        command += ["--replay", str(options.replay)]
    return ChildPlan(command, environment, folder, settings, Address(LOOPBACK, port))


def start_child(plan: ChildPlan, output: Path) -> Child:
    """Bind this process and all it starts to a job object, and start the agent."""
    return Child(plan.command, plan.environment, output, Job())
