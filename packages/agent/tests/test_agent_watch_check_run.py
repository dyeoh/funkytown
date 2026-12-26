"""The whole check against stand-ins, with an agent in this process for a child; and the child itself."""

from __future__ import annotations

import json
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import suppress
from datetime import timedelta
from pathlib import Path
from typing import Any

import cv2
import pytest
from agent_rig import own_threads, until
from legacy_standin import LegacyStandIn
from maple_agent.api import MemoryReader
from maple_agent.bootstrap import Agent, Given, Outside, build_context
from maple_agent.bundle import copy_assets, seal
from maple_agent.folders import installation
from maple_agent.watch_check import Options, WatchCheck
from maple_agent.watch_check import child as child_module
from maple_agent.watch_check.__main__ import LOCK_FILE, main, options_of
from maple_agent.watch_check.child import ChildError, Use
from maple_agent.watch_check.errors import CheckAbortedError
from maple_agent.watch_check.http_page import Address, PageError, Request, fetch
from maple_agent.watch_check.options import Patience, Surroundings
from maple_agent.watch_check.ports import free_port
from maple_agent.watch_check.start import ChildPlan, plan_child
from maple_contracts.api.v1 import MachineMemory, MemoryResponse
from maple_contracts.common import BuildStamp
from maple_core.file_lock import file_lock
from maple_core.logging import RingBufferHandler
from maple_core.timing import Deadline
from maple_vision.capture.replay import ReplayBackend
from test_agent_watch_whole import round_with_a_rune_and_a_panel

TOKEN = "check-token-0123456789-0123456789-abcdef"
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="a job object is Windows'")


@pytest.fixture(autouse=True)
def nothing_left() -> Iterator[None]:
    yield
    until(lambda: own_threads() == [])


@pytest.fixture(autouse=True)
def one_image_thread() -> Iterator[None]:
    """As the child's own process has it; here it is everybody's."""
    before = cv2.getNumThreads()
    cv2.setNumThreads(1)
    yield
    cv2.setNumThreads(before)


class InThisProcess:
    """In the place of the child: the same agent on its real port, built from the child's own plan."""

    pid = 4242
    priority = "below_normal"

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
        self.priority = InThisProcess.priority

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
        return Surroundings(bundle=lambda: self.root, memory=memory, step_back=lambda: True, start=self.start)

    @property
    def summary(self) -> dict[str, Any]:
        return json.loads((self.out / "watch_summary.json").read_text(encoding="utf-8"))

    @property
    def full_log(self) -> str:
        return (self.data / "logs" / "watch_check.log").read_text(encoding="utf-8")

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


def sees(child: InThisProcess, what: str) -> bool:
    """True once a watcher of the agent sees ``what``."""
    current = [eye.current for eye in child.context.watchers._eyes]
    return any(one is not None and one.sight.what.value == what for one in current)


def test_a_check_to_its_end_matches_what_both_saw_and_only_reads_the_legacy_bot(rig: Rig):
    def legacy_sees_it_too(child: InThisProcess) -> None:
        def look() -> None:
            until(lambda: sees(child, "rune"))
            rig.legacy.write("[Rune] Target position: (0.747, 0.088)")
            until(lambda: sees(child, "captcha"))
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
    assert (judged["length"], judged["legacy_capture"]) == ("not_exercised", "pass")
    agent = told["agent"]
    assert (agent["input_backends"], agent["input_refused"]) == (["none"], 0.0)
    assert (agent["exit_code"], agent["ended_by_force"], agent["gone"]) == (0, False, True)
    assert (agent["priority"], agent["image_threads"], agent["event_connections"]) == ("below_normal", 1.0, 1)
    assert told["agent_reported"] == "a5555fb1"
    assert (told["legacy"]["baseline"], told["legacy"]["restarts"]) == (29.4, [])
    assert told["legacy"]["capture_rate_during"]["median"] == 29.4
    assert TOKEN not in "".join(file.read_text(encoding="utf-8") for file in rig.out.iterdir())
    assert sorted(file.name for file in rig.out.iterdir()) == ["watch_agent.log", "watch_run.log", "watch_summary.json"]


def test_what_is_seen_before_the_events_are_listened_to_is_no_event_that_is_missing(rig: Rig):
    def see_a_rune_first(child: InThisProcess) -> None:
        until(lambda: sees(child, "rune"))
        [rune] = [eye.current for eye in child.context.watchers._eyes if eye.plan.name == "rune"]
        assert rune is not None
        line = {"event": "watch.seen", "timestamp": rune.seen_at.isoformat(), "what": "rune", "watcher": "rune"}
        line |= {"number": rune.number, "seen_at": rune.seen_at.isoformat(timespec="milliseconds")}
        (rig.data / "logs" / "agent.log").write_text(json.dumps(line) + "\n", encoding="utf-8")
        rig.legacy.write("[Rune] Target position: (0.747, 0.088)", at=rune.seen_at.astimezone() + timedelta(seconds=8))

    rig.as_it_starts = see_a_rune_first
    _, told = rig.check(seconds=16.0)
    assert told["outcome"] == "COMPLETE"
    [pair] = told["sightings"]["rune"]["pairs"]
    assert (pair["in_log"], pair["in_events"]) == (True, False)
    [events] = [one for one in told["verdict"]["criteria"] if one["name"] == "events"]
    assert (events["result"], events["found"]) == ("pass", "1 of 1")  # the captcha, which came later


def test_a_legacy_bot_that_is_started_again_is_said(rig: Rig):
    def restart(_child: InThisProcess) -> None:
        rig.legacy.restart()

    rig.as_it_starts = restart
    _, told = rig.check(seconds=2.0)
    assert told["outcome"] == "COMPLETE"
    [when] = told["legacy"]["restarts"]
    assert when["after"] < when["before"]
    assert "the legacy bot was started again between" in (rig.out / "watch_run.log").read_text(encoding="utf-8")


def test_a_legacy_bot_that_slows_down_ends_the_agent_at_once(rig: Rig):
    def slow_down(_child: InThisProcess) -> None:
        rig.legacy.rate = 11.0

    rig.as_it_starts = slow_down
    code, told = rig.check(seconds=60.0)
    assert (code, told["outcome"]) == (1, "ABORTED")
    assert "capture fell to 11.0 images a second" in told["reason"]
    assert (told["agent"]["gone"], told["agent"]["exit_code"]) == (True, 0)
    assert rig.legacy.logs_read == 2  # the second only when the agent was gone
    assert told["verdict"]["result"] == "fail"
    assert (told["agent"]["input_refused"], len(told["agent"]["watchers"])) == (0.0, 8)


def test_a_machine_that_runs_out_of_memory_ends_the_agent(rig: Rig):
    def eat(_child: InThisProcess) -> None:
        rig.free_mb = 450

    rig.as_it_starts = eat
    _, told = rig.check(seconds=60.0)
    assert told["reason"] == "the machine has only 450 MB of memory free"
    assert (told["agent"]["gone"], told["machine"]["memory_lowest_free_mb"]) == (True, 450)


SECRET = "Bearer tok_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 in C:\\Users\\Somebody\\x"


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (KeyboardInterrupt(), "ended by hand"),
        (ZeroDivisionError(SECRET), "the check itself failed (ZeroDivisionError)"),
        (OSError(5, SECRET, SECRET), "the check itself failed (OSError)"),
    ],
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
    served = "".join(file.read_text(encoding="utf-8") for file in rig.out.iterdir()).lower()
    assert not [word for word in ("bearer", "somebody", "traceback", str(rig.data).lower()) if word in served]
    assert isinstance(error, KeyboardInterrupt) or "Somebody" in rig.full_log  # it is all there


def test_a_second_ctrl_c_cuts_the_ending_short_no_more(rig: Rig):
    def interrupt_the_ending(child: InThisProcess) -> None:
        wait, rig_memory = child.wait, rig.memory

        def interrupted_wait(timeout_s: float) -> bool:
            signal.raise_signal(signal.SIGINT)
            return wait(timeout_s)

        def fail() -> MemoryResponse:
            signal.raise_signal(signal.SIGINT)
            return rig_memory()

        child.wait = interrupted_wait  # type: ignore[method-assign]
        rig.look_at_memory = fail

    rig.as_it_starts = interrupt_the_ending
    before = signal.getsignal(signal.SIGINT)
    code, told = rig.check(seconds=60.0)
    assert (code, told["outcome"], told["reason"]) == (1, "ABORTED", "it was ended by hand (Ctrl+C)")
    assert (told["agent"]["gone"], told["agent"]["exit_code"]) == (True, 0)
    assert signal.getsignal(signal.SIGINT) is before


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
    agent = told["agent"]
    assert (agent["gone"], agent["exit_code"], agent["ended_by_force"]) == (True, None, True)


def test_an_agent_that_is_not_as_it_was_asked_to_be_is_ended(rig: Rig):
    def normal(child: InThisProcess) -> None:
        child.priority = "normal"

    rig.as_it_starts = normal
    _, told = rig.check(1.0)
    assert (told["reason"], told["agent"]["gone"]) == ("the agent does not run below normal priority", True)
    rig.as_it_starts = lambda _child: cv2.setNumThreads(2)
    _, told = rig.check(1.0)
    assert told["reason"] == "the agent does not keep to 1 thread for its pictures"


def test_nothing_is_started_when_the_bot_is_absent_idle_or_the_bundle_is_damaged(rig: Rig):
    rig.legacy.state = "Idle"
    code, told = rig.check(1.0)
    assert (code, told["outcome"], rig.child) == (1, "ABORTED", None)
    assert "did not farm for two minutes" in told["reason"]
    assert told["agent"]["gone"] is None
    rig.legacy.state = "Enabled"
    (rig.root / "assets" / "models.toml").write_text("other", encoding="utf-8")
    _, told = rig.check(1.0)
    assert told["reason"] == "the bundle is not whole: 1 files or more are wrong"
    assert "assets/models.toml" in rig.full_log
    assert rig.child is None


def test_a_bundle_that_changes_while_the_check_waits_is_not_started(rig: Rig):
    status = rig.legacy.status

    def meddle() -> dict[str, Any]:
        (rig.root / "added.py").write_text("", encoding="utf-8")
        return status()

    rig.legacy.status = meddle  # type: ignore[method-assign]
    _, told = rig.check(1.0)
    assert told["reason"] == "the bundle was changed since it was checked"
    assert rig.child is None


def test_too_little_memory_and_a_page_that_is_not_there_start_nothing(rig: Rig):
    rig.free_mb = 1499
    _, told = rig.check(1.0)
    assert "only 1499 MB of memory is free" in told["reason"]
    options = Options(
        legacy=Address("127.0.0.1", free_port()),
        out=rig.out,
        data_dir=rig.data,
        patience=Patience(legacy_s=0.2, look_s=0.1),
    )
    assert WatchCheck(options, rig.around()).run() == 1
    told = rig.summary
    assert "does not answer" in told["reason"]
    assert rig.child is None


def plan(rig: Rig, port: int = 0) -> ChildPlan:
    return plan_child(Options(agent_port=port, data_dir=rig.data))


def test_a_port_that_is_taken_is_noticed_before_the_agent_starts(rig: Rig):
    with pytest.raises(CheckAbortedError, match=f"port {rig.legacy.port} already"):
        plan(rig, rig.legacy.port)
    assert plan(rig).address.port != rig.legacy.port


def test_the_child_gets_the_variables_it_needs_and_no_stray_one(rig: Rig, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MAPLE_AGENT_WATCHERS__RUNE", "false")
    monkeypatch.setenv("PYTHONPATH", "elsewhere")
    monkeypatch.setenv("SOMEBODYS_PASSWORD", "x")
    made = plan(rig)
    assert not {"MAPLE_AGENT_WATCHERS__RUNE", "PYTHONPATH", "SOMEBODYS_PASSWORD"} & set(made.environment)
    assert (made.settings.watch_only, made.settings.image_threads, made.settings.watchers.rune) == (True, 1, True)
    assert made.environment["CHECK_TOKEN"] == TOKEN  # the settings file keeps the token there
    assert made.command[1:5] == ["-I", "-B", "-m", "maple_agent"]


def test_a_settings_file_that_cannot_be_used_is_said_without_its_text(rig: Rig):
    (rig.data / "settings.toml").write_text(f"watch_only = {SECRET}", encoding="utf-8")
    _, told = rig.check(1.0)
    assert told["reason"] == "the agent's settings file cannot be used"
    assert "Somebody" not in "".join(file.read_text(encoding="utf-8") for file in rig.out.iterdir())


def test_a_second_check_touches_nothing_of_the_first(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    out, data = tmp_path / "out", tmp_path / "data"
    out.mkdir()
    (out / "watch_summary.json").write_text("the first one's", encoding="utf-8")
    with file_lock(data / LOCK_FILE, Deadline.after(5.0)):
        assert main(["--out", str(out), "--data-dir", str(data)]) == 1
    assert "another check is running" in capsys.readouterr().err
    assert (out / "watch_summary.json").read_text(encoding="utf-8") == "the first one's"


def test_the_command_line_has_a_game_machines_defaults(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    options = options_of([])
    assert (options.minutes, str(options.legacy), options.agent_port) == (60.0, "127.0.0.1:8377", 7777)
    assert options.replay is None
    with pytest.raises(SystemExit):
        options_of(["--minutes", "0"])
    capsys.readouterr()
    assert main(["--out", str(tmp_path / "no" / "legacy"), "--data-dir", str(tmp_path / "data")]) == 1
    assert "Nothing was run" in capsys.readouterr().err


# --- one request -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\nshort", "IncompleteRead"),
        (b"HTTP/1.1 503 No\r\nContent-Length: 99999999999\r\n\r\n", "answered 503"),
        (b"HTTP/1.1 200 OK\r\nContent-Length: 99999999999\r\n\r\n", "too much"),
        (b"HTTP/1.1 200 OK\r\n\r\nendless", "without a length"),
        (b"", "RemoteDisconnected"),
        (None, "took too long"),
    ],
)
def test_an_answer_that_is_not_whole_or_not_in_time_is_none(answer: bytes | None, why: str):
    done = threading.Event()

    def serve() -> None:
        connection, _ = listener.accept()
        with connection:
            connection.recv(65536)
            if answer is not None:
                connection.sendall(answer)
                return
            connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n")
            with suppress(OSError):
                while not done.wait(0.05):  # a byte now and then: no single read is ever late
                    connection.sendall(b"x")

    with socket.create_server(("127.0.0.1", 0)) as listener:
        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        began = time.monotonic()
        with pytest.raises(PageError, match=why):
            fetch(Address("127.0.0.1", listener.getsockname()[1]), Request("/x", 0.6))
        done.set()
        thread.join(5.0)
    assert time.monotonic() - began < 5.0


# --- the child itself --------------------------------------------------------------------------
# A job object ends the process that made it too, so each of these is the check's part in a process of its own.


SLEEPER = "import time; print('here', flush=True); time.sleep(60)"
STARTS_ONE = (
    "import sys, os, pathlib, time\n"
    "from maple_agent.watch_check.child import Child, Job\n"
    f"child = Child([sys.executable, '-c', {SLEEPER!r}], dict(os.environ), pathlib.Path(sys.argv[1]), Job())\n"
)


def running(pid: int) -> bool:
    listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True, timeout=20)
    return f'"{pid}"'.encode() in listed.stdout


def ended(script: str, said: Path) -> subprocess.CompletedProcess[str]:
    """``script`` run to its end after a child was started."""
    command = [sys.executable, "-c", STARTS_ONE + script, str(said)]
    return subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)


@windows_only
def test_a_child_is_measured_and_ended_by_force_and_the_check_goes_on(tmp_path: Path):
    said = tmp_path / "said.log"
    done = ended(
        "use, early = child.use(), child.wait(1.0)\n"
        "gone = child.end()\n"
        "print(child.pid, use.peak_private_mb >= use.private_mb > 0, early, gone, child.exit_code, end='')\n"
        "print(' ', pathlib.Path(sys.argv[1]).read_text().strip())\n"
        "sys.exit(3)\n",
        said,
    )
    assert done.returncode == 3, done.stderr  # its own code: the job's end at its exit does not change that
    pid, *rest = done.stdout.split()
    assert rest == ["True", "False", "True", "1", "here"]
    assert not running(int(pid))


@windows_only
def test_the_child_runs_below_normal_priority_as_windows_says(tmp_path: Path):
    assert ended("print(child.priority); child.end()", tmp_path / "said.log").stdout.strip() == "below_normal"


@windows_only
@pytest.mark.parametrize("how", ["killed", "leaves without a word"])
def test_the_child_ends_with_the_check_however_that_ends(tmp_path: Path, how: str):
    """Right after the start, as the closing of the window does it: nothing of the check gets a chance to clean up."""
    last = "os._exit(0)\n" if how != "killed" else "time.sleep(60)\n"
    script = STARTS_ONE + "print(child.pid, *child._job.others(), flush=True)\n" + last
    with subprocess.Popen(
        [sys.executable, "-c", script, str(tmp_path / "said.log")], stdout=subprocess.PIPE, text=True
    ) as check:
        stop = threading.Timer(30.0, check.kill)  # the bound on the next line
        stop.start()
        assert check.stdout is not None
        pids = [int(number) for number in check.stdout.readline().split()]
        stop.cancel()
        assert pids
        if how == "killed":
            check.kill()
    until(lambda: not any(running(pid) for pid in pids))


@windows_only
def test_an_interrupt_in_the_middle_of_the_start_leaves_no_child(tmp_path: Path):
    script = (
        "import sys, os, pathlib, subprocess\n"
        "from maple_agent.watch_check import child as module\n"
        "real, made = subprocess.Popen, []\n"
        "def interrupted(*args, **more):\n"
        "    made.append(real(*args, **more))\n"
        "    raise KeyboardInterrupt\n"
        "job = module.Job()\n"
        "module.subprocess.Popen = interrupted\n"
        "try:\n"
        f"    module.Child([sys.executable, '-c', {SLEEPER!r}], dict(os.environ), pathlib.Path(sys.argv[1]), job)\n"
        "except KeyboardInterrupt:\n"
        "    print(made[0].wait(20), len(job.others()))\n"
    )
    command = [sys.executable, "-c", script, str(tmp_path / "said.log")]
    done = subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)
    assert done.stdout.split() == ["1", "0"], done.stderr


@windows_only
def test_a_check_that_cannot_be_bound_to_its_job_starts_nothing(monkeypatch: pytest.MonkeyPatch):
    closed: list[int] = []

    class Refusing:
        def CreateJobObjectW(self, *_args: object) -> int:
            return 77

        def SetInformationJobObject(self, *_args: object) -> int:
            return 1

        def GetCurrentProcess(self) -> int:
            return -1

        def AssignProcessToJobObject(self, *_args: object) -> int:
            return 0

        def CloseHandle(self, handle: int) -> int:
            closed.append(handle)
            return 1

    monkeypatch.setattr(child_module, "windows_calls", lambda: (Refusing(), None))
    with pytest.raises(ChildError, match="could not be bound"):
        child_module.Job()
    assert closed == [77]


@windows_only
def test_a_program_that_is_not_there_is_an_error_of_its_own(tmp_path: Path):
    class NobodyElse:
        def end_others(self) -> None:
            pass

    with pytest.raises(ChildError, match="could not be started"):
        child_module.Child([str(tmp_path / "none.exe")], {}, tmp_path / "said.log", NobodyElse())  # type: ignore[arg-type]
