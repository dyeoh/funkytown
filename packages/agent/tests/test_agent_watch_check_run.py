"""The whole check against stand-ins, with an agent in this process for a child; and the child itself."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from agent_rig import own_threads, until
from legacy_standin import LegacyStandIn
from maple_agent.api import MemoryReader
from maple_agent.bootstrap import Agent, Given, Outside, build_context
from maple_agent.bundle import copy_assets, seal
from maple_agent.folders import installation
from maple_agent.watch_check import Options, WatchCheck
from maple_agent.watch_check.__main__ import main, options_of
from maple_agent.watch_check.child import Child, ChildError, Use
from maple_agent.watch_check.http_page import Address
from maple_agent.watch_check.ports import free_port, somebody_listens
from maple_agent.watch_check.runner import ChildPlan, Patience, Surroundings
from maple_contracts.api.v1 import MachineMemory, MemoryResponse
from maple_contracts.common import BuildStamp
from maple_core.logging import RingBufferHandler
from maple_vision.capture.replay import ReplayBackend
from test_agent_watch_whole import round_with_a_rune_and_a_panel

TOKEN = "check-token-0123456789-0123456789-abcdef"
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="a job object is Windows'")


@pytest.fixture(autouse=True)
def nothing_left() -> Iterator[None]:
    yield
    until(lambda: own_threads() == [])


class InThisProcess:
    """In the place of the child: the same agent on its real port, built from the child's own plan."""

    pid = 4242

    def __init__(self, plan: ChildPlan, root: Path, recording: Path) -> None:
        plan.folder.make()
        outside = Outside(
            prepare=lambda: None,
            open_capture=lambda _title: ReplayBackend(recording),
            open_desktop=lambda: None,
            installation=lambda: root,
        )
        self.context = build_context(Given(plan.settings, plan.folder, RingBufferHandler()), outside)
        self._agent = Agent(self.context)
        self._agent.start()
        self.exit_code: int | None = None
        self.hangs = False
        self.killed = False

    def __enter__(self) -> InThisProcess:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.end()

    def use(self) -> Use:
        return Use(200.0, 210.0, 1.0)

    def wait(self, timeout_s: float) -> bool:
        if not self.hangs and self.context.stop.wait(timeout_s):
            self.exit_code = 0 if self._agent.stop() else 3
        return self.exit_code is not None

    def end(self) -> bool:
        self.killed = self.killed or self.exit_code is None
        return self._agent.stop()


class Rig:
    """A made bundle, a made recording, a stand-in for the legacy bot, and the check between them."""

    def __init__(self, folder: Path, legacy: LegacyStandIn, monkeypatch: pytest.MonkeyPatch) -> None:
        self.legacy = legacy
        self.root = folder / "bundle"
        copy_assets(installation() / "assets", self.root / "assets")
        seal(self.root, BuildStamp(version="1.37.0", commit="a5555fb1"))
        self.recording = round_with_a_rune_and_a_panel(folder / "round")
        self.data = folder / "data"
        self.data.mkdir()
        monkeypatch.setenv("CHECK_TOKEN", TOKEN)
        (self.data / "settings.toml").write_text('watch_only = false\n[api]\ntoken = "env:CHECK_TOKEN"\n', "utf-8")
        self.out = folder / "out"
        self.child: InThisProcess | None = None
        self.as_it_starts: Callable[[InThisProcess], None] = lambda _child: None
        self.free_mb = 2900
        self.look_at_memory = self.memory
        self.agent_s = 15.0

    def memory(self) -> MemoryResponse:
        free = self.free_mb
        machine = MachineMemory(total_mb=6000, free_mb=free, used_percent=50, commit_mb=5000, commit_limit_mb=9000)
        return MemoryResponse(memory=machine, processes=[])

    def start(self, plan: ChildPlan, _output: Path) -> Any:
        self.child = InThisProcess(plan, self.root, self.recording)
        self.as_it_starts(self.child)
        return self.child

    def around(self) -> Surroundings:
        memory = MemoryReader(lambda: self.look_at_memory())
        return Surroundings(bundle=lambda: self.root, memory=memory, step_back=lambda: None, start=self.start)

    def check(self, seconds: float) -> tuple[int, dict[str, Any]]:
        patience = Patience(legacy_s=1.0, farming_s=4.0, agent_s=self.agent_s, look_s=0.1)
        options = Options(
            minutes=seconds / 60,
            legacy=Address("127.0.0.1", self.legacy.port),
            agent_port=0,
            data_dir=self.data,
            out=self.out,
            patience=patience,
        )
        code = WatchCheck(options, self.around()).run()
        return code, json.loads((self.out / "watch_summary.json").read_text(encoding="utf-8"))


@pytest.fixture
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Rig]:
    with LegacyStandIn(window_s=0.5) as legacy:
        yield Rig(tmp_path, legacy, monkeypatch)


def test_a_check_to_its_end_matches_what_both_saw_and_only_reads_the_legacy_bot(rig: Rig):
    def legacy_sees_it_too(child: InThisProcess) -> None:
        def look() -> None:
            until(lambda: child.context.watchers.idle_s() is not None)
            time.sleep(1.5)
            rig.legacy.write("[Rune] Target position: (0.747, 0.088)")
            until(lambda: any(facts.name == "text_panel" and facts.on for facts in child.context.watchers.facts))
            time.sleep(2.0)
            rig.legacy.write("[LieDetector] Captcha detected (score=0.95) - stopping the bot and solving")

        threading.Thread(target=look, daemon=True).start()

    rig.as_it_starts = legacy_sees_it_too
    code, told = rig.check(seconds=14.0)
    assert (code, told["outcome"], told["reason"]) == (0, "COMPLETE", "")
    assert set(rig.legacy.methods) == {"GET"}
    assert rig.legacy.logs_read == 2  # it costs the bot something: before the agent and after it
    kinds = told["sightings"]
    assert (kinds["rune"]["matched"], kinds["rune"]["legacy"]) == (1, 1)
    assert (kinds["captcha"]["matched"], kinds["captcha"]["legacy"]) == (1, 1)
    judged = {one["name"]: one["result"] for one in told["verdict"]["criteria"]}
    assert (judged["runes"], judged["lie_detectors"], judged["no_input"]) == ("pass", "pass", "pass")
    assert judged["length"] == "not_exercised"
    assert (told["agent"]["input_backends"], told["agent"]["input_refused"]) == (["none"], 0.0)
    assert (told["agent"]["exit_code"], told["agent"]["gone"]) == (0, True)
    assert told["agent"]["event_connections"] >= 1
    assert told["agent_reported"] == "a5555fb1"
    assert told["legacy"]["baseline"] == 29.4
    assert told["legacy"]["capture_rate_during"]["median"] == 29.4
    assert TOKEN not in "".join(file.read_text(encoding="utf-8") for file in rig.out.iterdir())


def test_a_legacy_bot_that_slows_down_ends_the_agent_at_once(rig: Rig):
    def slow_down(_child: InThisProcess) -> None:
        rig.legacy.rate = 11.0

    rig.as_it_starts = slow_down
    code, told = rig.check(seconds=60.0)
    assert (code, told["outcome"]) == (1, "ABORTED")
    assert "capture fell to 11.0 images a second" in told["reason"]
    assert (told["agent"]["gone"], told["agent"]["exit_code"]) == (True, 0)
    assert told["verdict"]["result"] == "fail"
    assert (told["agent"]["input_refused"], len(told["agent"]["watchers"])) == (0.0, 8)


def test_a_machine_that_runs_out_of_memory_ends_the_agent(rig: Rig):
    def eat(_child: InThisProcess) -> None:
        rig.free_mb = 450

    rig.as_it_starts = eat
    _, told = rig.check(seconds=60.0)
    assert told["reason"] == "the machine has only 450 MB of memory free"
    assert (told["agent"]["gone"], told["machine"]["memory_lowest_free_mb"]) == (True, 450)


@pytest.mark.parametrize(
    ("error", "reason"),
    [(KeyboardInterrupt(), "ended by hand"), (ZeroDivisionError("odd"), "the check itself failed: ZeroDivisionError")],
)
def test_whatever_ends_the_check_the_agent_goes_and_the_result_is_written(rig: Rig, error: BaseException, reason: str):
    def interrupt(_child: InThisProcess) -> None:
        def fail() -> MemoryResponse:
            raise error

        rig.look_at_memory = fail

    rig.as_it_starts = interrupt
    code, told = rig.check(seconds=60.0)
    assert (code, told["outcome"], told["agent"]["gone"]) == (1, "ABORTED", True)
    assert reason in told["reason"]


def test_an_agent_that_ends_by_itself_is_said_with_its_code(rig: Rig):
    def die(child: InThisProcess) -> None:
        child.exit_code = 3

    rig.as_it_starts = die
    _, told = rig.check(seconds=60.0)
    assert told["reason"] == "the agent ended by itself (exit code 3)"
    assert (told["agent"]["exit_code"], told["agent"]["gone"]) == (3, True)


def test_an_agent_that_does_not_answer_or_end_is_ended_by_force(rig: Rig):
    def hang(child: InThisProcess) -> None:
        child.hangs = True
        until(lambda: child.context.api.address is not None)
        assert child.context.api.close(5.0)  # its API is gone, and it runs on

    rig.as_it_starts = hang
    rig.agent_s = 3.0
    code, told = rig.check(1.0)
    assert (code, told["outcome"]) == (1, "ABORTED")
    assert "did not answer after its start" in told["reason"]
    assert rig.child is not None
    assert rig.child.killed
    assert told["agent"]["gone"] is True


def test_nothing_is_started_when_the_bot_is_absent_idle_or_the_bundle_is_damaged(rig: Rig):
    rig.legacy.state = "Idle"
    code, told = rig.check(1.0)
    assert (code, told["outcome"], rig.child) == (1, "ABORTED", None)
    assert "did not farm for a whole minute" in told["reason"]
    assert told["agent"]["gone"] is None
    rig.legacy.state = "Enabled"
    (rig.root / "assets" / "models.toml").write_text("other", encoding="utf-8")
    _, told = rig.check(1.0)
    assert "models.toml" in told["reason"]
    assert rig.child is None


def test_too_little_memory_and_a_page_that_is_not_there_start_nothing(rig: Rig):
    rig.free_mb = 1499
    _, told = rig.check(1.0)
    assert "only 1499 MB of memory is free" in told["reason"]
    options = Options(
        legacy=Address("127.0.0.1", free_port()), out=rig.out, patience=Patience(legacy_s=0.2, look_s=0.1)
    )
    assert WatchCheck(options, rig.around()).run() == 1
    told = json.loads((rig.out / "watch_summary.json").read_text(encoding="utf-8"))
    assert "does not answer" in told["reason"]
    assert rig.child is None


def test_a_port_that_is_taken_is_noticed_before_the_agent_starts(rig: Rig):
    assert somebody_listens(Address("127.0.0.1", rig.legacy.port))
    assert not somebody_listens(Address("127.0.0.1", free_port()))


def test_the_command_line_has_a_game_machines_defaults(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    options = options_of([])
    assert (options.minutes, str(options.legacy), options.agent_port) == (60.0, "127.0.0.1:8377", 7777)
    assert options.replay is None
    with pytest.raises(SystemExit):
        options_of(["--minutes", "0"])
    capsys.readouterr()
    assert main(["--out", str(tmp_path / "no" / "legacy")]) == 1
    assert "nothing was run" in capsys.readouterr().err


# --- the child itself --------------------------------------------------------------------------


SLEEPER = "import time; print('here', flush=True); time.sleep(60)"


def runs(pid: int) -> bool:
    listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, timeout=20)
    return str(pid) in listed.stdout


@windows_only
def test_a_child_is_measured_waited_for_and_ended(tmp_path: Path):
    said = tmp_path / "said.log"
    with Child([sys.executable, "-c", SLEEPER], {"SYSTEMROOT": r"C:\Windows"}, said) as child:
        until(lambda: said.read_bytes() != b"")
        use = child.use()
        assert use is not None
        assert use.peak_private_mb >= use.private_mb > 0
        assert not child.wait(0.05)
        assert runs(child.pid)
    assert child.exit_code is not None
    assert not runs(child.pid)


@windows_only
def test_the_child_ends_with_the_check_however_that_ends(tmp_path: Path):
    """The check is killed, as the closing of its window does it, and gets no chance to clean up."""
    script = (
        "import sys, os, pathlib, time\n"
        "from maple_agent.watch_check.child import Child\n"
        f"child = Child([sys.executable, '-c', {SLEEPER!r}], dict(os.environ), pathlib.Path(sys.argv[1]))\n"
        "print(child.pid, flush=True)\n"
        "time.sleep(60)\n"
    )
    command = [sys.executable, "-c", script, str(tmp_path / "said.log")]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as check:
        assert check.stdout is not None
        pid = int(check.stdout.readline())
        assert runs(pid)
        check.kill()
    until(lambda: not runs(pid))


@windows_only
def test_a_program_that_is_not_there_is_an_error_of_its_own(tmp_path: Path):
    with pytest.raises(ChildError, match="could not be started"):
        Child([str(tmp_path / "none.exe")], {}, tmp_path / "said.log")
