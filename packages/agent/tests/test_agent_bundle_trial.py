"""The built bundle on this PC: its own starter, its own Python, stand-ins for the game and the legacy bot.

By hand only, never in CI (it needs ``scripts/vm/Build-AgentBundle.ps1`` first, and takes some six minutes):

    uv run python -m pytest packages/agent/tests/test_agent_bundle_trial.py -m bundle -s

Every port is one the system chose, and the agent's data folder is a temporary one.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path, PureWindowsPath
from typing import Any

import pytest
from agent_rig import screen
from legacy_standin import LegacyStandIn, local_now
from maple_agent.api import MemoryReader
from maple_agent.api.settings import TOKEN_REF
from maple_agent.api.tokens import fingerprint, read_token
from maple_agent.folders import installation
from maple_core.secrets import default_resolver
from maple_core.timing import Deadline, wait_until
from maple_vision.capture.replay import INDEX, FrameFolderWriter
from maple_vision.frames import Frame
from watch_scenes import with_panel, with_rune

ROOT = installation()
BUNDLE = Path(os.environ.get("MAPLE_BUNDLE", ROOT / "dist" / "agent-bundle"))
FREE_MB = 2000
FRAMES_PER_S = 30
RUNE_FROM_S, PANEL_FROM_S, PLAIN_FROM_S, END_S = 50, 90, 110, 420
AGENT = "-m maple_agent --data-dir"

pytestmark = [
    pytest.mark.bundle,
    pytest.mark.skipif(sys.platform != "win32", reason="the bundle is for Windows"),
    pytest.mark.skipif(not (BUNDLE / "build_stamp.json").is_file(), reason="no bundle was built"),
]


@pytest.fixture(scope="module")
def recording(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Seven minutes of a made game: a rune appears, then a Lie Detector's panel, then both are gone."""
    folder = tmp_path_factory.mktemp("game") / "round"
    pictures = (screen(), with_rune(), with_panel(with_rune()), screen((60, 40)))
    with FrameFolderWriter(folder) as writer:
        for number, picture in enumerate(pictures, start=1):
            writer.add(Frame(picture, number, number / FRAMES_PER_S))
    index = folder / INDEX
    plain, rune, both, after = (json.loads(line) for line in index.read_text(encoding="utf-8").splitlines())
    parts = ((plain, RUNE_FROM_S), (rune, PANEL_FROM_S), (both, PLAIN_FROM_S), (after, END_S))
    lines: list[str] = []
    for line, until_s in parts:
        numbers = range(len(lines) + 1, until_s * FRAMES_PER_S + 1)
        lines.extend(json.dumps(line | {"seq": seq, "captured_at": seq / FRAMES_PER_S}) for seq in numbers)
    index.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return folder


def powershell(script: str) -> str:
    command = ["powershell", "-NoProfile", "-Command", script]
    return subprocess.run(command, capture_output=True, text=True, timeout=60, check=False).stdout


def agent_processes(data: Path) -> list[int]:
    """The agents that were started with this data folder. Compared here, where nothing needs escaping."""
    found = powershell(
        "@(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        "Select-Object ProcessId, CommandLine) | ConvertTo-Json -Compress"
    )
    listed = json.loads(found or "[]")
    processes = listed if isinstance(listed, list) else [listed]
    lines = [(process["ProcessId"], process["CommandLine"] or "") for process in processes]
    return [number for number, line in lines if AGENT in line and str(data) in line]


def played_from(log: Path) -> datetime | None:
    """When the recording began to play, by the agent's own log; None before it."""
    if not log.is_file():
        return None
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        if '"capture.session_started"' in line and line.endswith("}"):
            return datetime.fromisoformat(json.loads(line)["timestamp"]).astimezone()
    return None


class Trial:
    """The starter run from the bundle, and what is seen of it from outside."""

    def __init__(self, folder: Path, legacy: LegacyStandIn, recording: Path) -> None:
        self.legacy = legacy
        self.out, self.data = folder / "out", folder / f"data-{folder.name}"
        self.recording = recording
        self.modules: list[PureWindowsPath] = []
        self.priority = ""
        self.pid = 0

    def run(self, minutes: float, once_it_plays: Callable[[datetime], None]) -> tuple[int, dict[str, Any], str]:
        command = ["cmd", "/c", str(BUNDLE / "run-watch-check.cmd"), "--minutes", str(minutes)]
        command += ["--out", str(self.out), "--data-dir", str(self.data), "--replay", str(self.recording)]
        command += ["--legacy-port", str(self.legacy.port), "--agent-port", "0"]
        # a workspace on the path, as somebody may have it: the bundle's Python must not look there
        ours = [str(ROOT / ".venv" / "Lib" / "site-packages"), str(ROOT / "packages" / "agent" / "src")]
        environment = {**os.environ, "PYTHONPATH": os.pathsep.join(ours), "PYTHONHOME": str(ROOT / ".venv")}
        with subprocess.Popen(
            command,
            env=environment,
            cwd=self.out.parent,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        ) as starter:
            watcher = threading.Thread(target=self._watch, args=(once_it_plays,), daemon=True)
            watcher.start()
            said, _ = starter.communicate(timeout=(minutes + 4) * 60)
            watcher.join(60)
        sys.stdout.write(said)
        told = json.loads((self.out / "watch_summary.json").read_text(encoding="utf-8"))
        sys.stdout.write(json.dumps(told, indent=1) + "\n")
        return starter.returncode, told, said

    def _watch(self, once_it_plays: Callable[[datetime], None]) -> None:
        log = self.data / "logs" / "agent.log"
        wait_until(lambda: played_from(log) is not None, Deadline.after(180.0), poll_s=0.2)
        began = played_from(log)
        assert began is not None
        once_it_plays(began)
        [self.pid] = agent_processes(self.data)
        said = f"$p = Get-Process -Id {self.pid}; $p.PriorityClass; $p.Modules | ForEach-Object {{ $_.FileName }}"
        looked = powershell(said).splitlines()
        self.priority, self.modules = looked[0], [PureWindowsPath(path) for path in looked[1:]]

    def check_what_is_served(self) -> None:
        """Nothing that is private is where the status page would serve it."""
        served = "".join(file.read_text(encoding="utf-8") for file in self.out.iterdir()).lower()
        token = read_token(default_resolver(self.data), TOKEN_REF)
        assert token is not None
        for private in (token, fingerprint(token), "bearer", str(self.data), Path.home().name, "traceback"):
            assert private.lower() not in served
            assert json.dumps(private.lower())[1:-1] not in served


@pytest.fixture
def trial(tmp_path: Path, recording: Path) -> Iterator[Trial]:
    memory = MemoryReader().read(0).memory
    if memory is None or memory.free_mb < FREE_MB:
        pytest.skip(f"less than {FREE_MB} MB of memory is free")
    with LegacyStandIn(window_s=10.0) as legacy:
        made = Trial(tmp_path, legacy, recording)
        yield made
        assert agent_processes(made.data) == []
    shutil.rmtree(made.data, ignore_errors=True)


def test_a_smoke_run_from_the_bundle_matches_what_both_saw(trial: Trial):
    def legacy_sees_it_too(began: datetime) -> None:
        def later(seconds: float, text: str) -> None:
            """The line has the recording's time, however late it is written."""
            at = began + timedelta(seconds=seconds)
            wait_s = (at - local_now()).total_seconds()
            timer = threading.Timer(max(0.0, wait_s), trial.legacy.write, (text, at))
            timer.daemon = True
            timer.start()

        later(RUNE_FROM_S + 14.0, "[Rune] Target position: (0.747, 0.088)")
        later(PANEL_FROM_S + 0.7, "[LieDetector] Captcha detected (score=0.95) - stopping the bot and solving")

    code, told, said = trial.run(2.5, legacy_sees_it_too)
    assert (code, told["outcome"]) == (0, "COMPLETE")
    assert "The check ran to its end, and nothing failed." in said
    assert "Done. You can close this window." in said
    judged = {one["name"]: one["result"] for one in told["verdict"]["criteria"]}
    assert "fail" not in judged.values()
    for kind in ("rune", "captcha"):
        assert (told["sightings"][kind]["legacy"], told["sightings"][kind]["matched"]) == (1, 1), kind
        [pair] = told["sightings"][kind]["pairs"]
        assert (pair["in_events"], pair["in_log"]) == (True, True)
    assert told["agent_reported"] == told["build"]["commit"]
    assert set(trial.legacy.methods) == {"GET"}
    assert "watch.seen" in (trial.out / "watch_agent.log").read_text(encoding="utf-8")
    trial.check_what_is_served()
    assert (trial.priority, told["agent"]["priority"], told["agent"]["image_threads"]) == (
        "BelowNormal",
        "below_normal",
        1,
    )
    bundle, root = PureWindowsPath(BUNDLE), PureWindowsPath(ROOT)
    ours = [path for path in trial.modules if path.is_relative_to(root)]
    assert {"cv2.pyd", "python311.dll"} <= {path.name.lower() for path in ours}
    assert [path for path in ours if not path.is_relative_to(bundle)] == []
    assert [path for path in trial.modules if path.name.lower() == "python311.dll" and path not in ours] == []


def test_a_legacy_bot_that_slows_down_aborts_it_and_the_agent_is_gone(trial: Trial):
    def slow_down(_began: datetime) -> None:
        trial.legacy.rate = 14.0

    code, told, said = trial.run(2.5, slow_down)
    assert (code, told["outcome"]) == (1, "ABORTED")
    assert "The check was CUT SHORT" in said
    trial.check_what_is_served()
    assert "capture fell to 14.0 images a second" in told["reason"]
    assert (told["agent"]["gone"], told["agent"]["exit_code"]) == (True, 0)
    assert told["minutes_watched"] < 1.0
    assert "Done. You can close this window." in said
