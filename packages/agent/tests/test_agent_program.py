"""The program itself, from its command line to its exit code, in a folder of the test's own."""

import dataclasses
import json
import logging
import shutil
import signal
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import cv2
import pytest
import structlog
from agent_rig import ask, command, on_any_port, own_threads, recording, until
from conftest import TOKEN, Store
from maple_agent import program
from maple_agent.api import LocalApi
from maple_agent.bootstrap import Agent, Outside
from maple_agent.runtime.inputs import BotThreadBackend
from maple_contracts.api.v1 import BotCommand
from maple_core.secrets import SecretResolver
from maple_input.backend import InputBackendError

LEGACY = Path(__file__).parent / "fixtures" / "legacy_config.json"


@pytest.fixture(autouse=True)
def logging_as_it_was(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """``main`` sets the process's logging up; other tests must not find it changed, nor the log file open.

    A logger that is used while structlog caches keeps that set-up for good, and a later test's
    ``capture_logs`` would hear nothing of it. So nothing is cached here.
    """
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    configure, before = structlog.configure, structlog.get_config()

    def configure_uncached(**config: Any) -> None:
        configure(**{**config, "cache_logger_on_first_use": False})

    monkeypatch.setattr(structlog, "configure", configure_uncached)
    yield
    configure(**before)
    for handler in set(root.handlers) - set(handlers):
        handler.close()
    root.handlers[:] = handlers
    root.setLevel(level)


def outside() -> Outside:
    return Outside(
        prepare=lambda: None,
        open_capture=lambda _title: None,
        secrets=lambda _root: SecretResolver([Store(TOKEN)]),
    )


class Run:
    """The program run here, on the main thread, with ``person`` on another one. The system picks the API's port."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.agent: Agent | None = None
        self.ended = threading.Event()
        load, build = program.load_agent_settings, program.Agent

        def made(context: Any) -> Agent:
            self.agent = build(context)
            return self.agent

        monkeypatch.setattr(program, "load_agent_settings", lambda file: on_any_port(load(file)))
        monkeypatch.setattr(program, "Agent", made)

    def main(self, words: list[str], person: Callable[[], None], given: Outside | None = None) -> int:
        thread = threading.Thread(target=person)
        thread.start()
        try:
            return program.main(words, given or outside())
        finally:
            self.ended.set()
            thread.join(20.0)

    def address(self) -> tuple[str, int]:
        """Where the API listens, once it does. Fails at once when the program has ended before."""

        def listens_or_ended() -> bool:
            return self.ended.is_set() or (self.agent is not None and self.agent.context.api.address is not None)

        until(listens_or_ended)
        address = None if self.agent is None else self.agent.context.api.address
        assert address is not None, "the program ended before its API listened"
        return address


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch) -> Run:
    return Run(monkeypatch)


def data_dir(folder: Path, text: str = "") -> Path:
    data = folder / "data"
    data.mkdir()
    (data / "settings.toml").write_text(text, encoding="utf-8")
    return data


def logged(data: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (data / "logs" / "agent.log").read_text(encoding="utf-8").splitlines()]


def test_the_program_runs_beside_a_legacy_bot_until_the_stop_command(tmp_path: Path, run: Run):
    data, legacy = data_dir(tmp_path), tmp_path / "legacy"
    (legacy / ".settings").mkdir(parents=True)
    shutil.copy(LEGACY, legacy / ".settings" / "config.json")
    before = {path: path.stat().st_mtime_ns for path in legacy.rglob("*")}
    states: list[str] = []

    def stop_it() -> None:
        address = run.address()
        until(lambda: run.ended.is_set() or ask(address, "/v1/status")[0] == 200)
        states.append(json.loads(ask(address, "/v1/status")[1])["state"])
        ask(address, "/v1/commands", command(BotCommand.STOP).model_dump(mode="json"))

    assert run.main(["--data-dir", str(data), "--legacy-settings", str(legacy)], stop_it) == 0
    assert states == ["client_closed"]
    assert own_threads() == []
    assert {path: path.stat().st_mtime_ns for path in legacy.rglob("*")} == before
    lines = logged(data)
    [started] = [line for line in lines if line["event"] == "agent.starting"]
    assert (started["watch_only"], started["input_backend"]) == (True, "none")
    assert started["legacy_preset_count"] == 2
    assert (lines[-1]["event"], lines[-1]["reason"]) == ("agent.stopped", "command")
    assert "MadeUpName" not in json.dumps(lines)


@pytest.mark.parametrize("name", [name for name in program.STOP_SIGNALS if hasattr(signal, name)])
def test_a_signal_stops_it_and_a_second_one_does_not_disturb_the_stop(
    tmp_path: Path, run: Run, monkeypatch: pytest.MonkeyPatch, name: str
):
    data, number = data_dir(tmp_path), getattr(signal, name)
    before = {each: signal.getsignal(getattr(signal, each)) for each in program.STOP_SIGNALS if hasattr(signal, each)}
    stop, again = Agent.stop, []

    def stop_while_more_come(agent: Agent) -> bool:
        for each in before:
            signal.raise_signal(getattr(signal, each))
            again.append(each)
        return stop(agent)

    monkeypatch.setattr(Agent, "stop", stop_while_more_come)

    def interrupt() -> None:
        run.address()
        signal.raise_signal(number)

    assert run.main(["--data-dir", str(data)], interrupt) == 0
    assert again == list(before)
    assert own_threads() == []
    assert (logged(data)[-1]["event"], logged(data)[-1]["reason"]) == ("agent.stopped", f"signal {name}")
    assert {each: signal.getsignal(getattr(signal, each)) for each in before} == before


def test_a_signal_during_the_rollback_of_a_failed_start_does_not_disturb_it(
    tmp_path: Path, run: Run, monkeypatch: pytest.MonkeyPatch
):
    data = data_dir(tmp_path)

    def fail(_api: LocalApi) -> None:
        signal.raise_signal(signal.SIGTERM)
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(LocalApi, "start", fail)
    assert run.main(["--data-dir", str(data)], lambda: None) == 1
    assert own_threads() == []
    events = [(line["event"], line.get("reason")) for line in logged(data)]
    assert ("agent.stopped", "start_failed") in events
    assert events[-1][0] == "agent.start_failed"


def test_handlers_are_put_back_when_one_cannot_be_installed(monkeypatch: pytest.MonkeyPatch):
    before, install = signal.getsignal(signal.SIGINT), signal.signal

    def refuse_sigterm(number: Any, handler: Any) -> Any:
        if number == signal.SIGTERM:
            raise OSError(22, "not this one")
        return install(number, handler)

    monkeypatch.setattr(signal, "signal", refuse_sigterm)
    with pytest.raises(OSError, match="not this one"), program.StopSignals():
        pass
    assert signal.getsignal(signal.SIGINT) is before


def test_a_bot_thread_that_dies_ends_the_program_with_a_code_of_its_own(
    tmp_path: Path, run: Run, monkeypatch: pytest.MonkeyPatch
):
    def broken(_backend: BotThreadBackend) -> None:
        raise ZeroDivisionError

    monkeypatch.setattr(BotThreadBackend, "claim", broken)
    data = data_dir(tmp_path)
    assert run.main(["--data-dir", str(data)], lambda: None) == 3
    assert logged(data)[-1]["reason"] == "bot_thread_failed"
    assert own_threads() == []


def test_a_stop_that_leaves_something_behind_has_a_code_of_its_own(
    tmp_path: Path, run: Run, monkeypatch: pytest.MonkeyPatch
):
    close = LocalApi.close
    monkeypatch.setattr(LocalApi, "close", lambda api, within_s: close(api, within_s) and False)
    data = data_dir(tmp_path)

    def interrupt() -> None:
        run.address()
        signal.raise_signal(signal.SIGINT)

    assert run.main(["--data-dir", str(data)], interrupt) == 3
    assert logged(data)[-1]["event"] == "agent.stopped_badly"


@pytest.mark.parametrize("error", [OSError(5, "disk"), ValueError("a bad manifest"), RuntimeError("no thread")])
def test_whatever_keeps_it_from_starting_is_logged_and_not_a_traceback(
    tmp_path: Path, run: Run, monkeypatch: pytest.MonkeyPatch, error: Exception
):
    def fail(_agent: Agent) -> None:
        raise error

    monkeypatch.setattr(Agent, "_begin", fail)
    data = data_dir(tmp_path)
    assert run.main(["--data-dir", str(data)], lambda: None) == 1
    assert logged(data)[-1]["event"] == "agent.start_failed"


def test_settings_that_are_wrong_end_it_before_anything_is_made(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    data = data_dir(tmp_path, "watch_only = 'false'")
    assert program.main(["--data-dir", str(data)], outside()) == 1
    assert "watch_only" in capsys.readouterr().err
    assert not (data / "logs").exists()
    new = tmp_path / "new"
    assert program.main(["--data-dir", str(new), "--settings", str(tmp_path / "none.toml")], outside()) == 1
    assert "no settings file" in capsys.readouterr().err
    assert not new.exists()


def test_a_file_that_cannot_be_used_is_named_for_what_it_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    data = data_dir(tmp_path)
    (data / "logs" / "agent.log").mkdir(parents=True)  # a folder where the log should be
    assert program.main(["--data-dir", str(data)], outside()) == 1
    assert "the log file" in capsys.readouterr().err
    (tmp_path / "file").write_text("", encoding="utf-8")
    assert program.main(["--data-dir", str(tmp_path / "file")], outside()) == 1
    assert "the data folder" in capsys.readouterr().err

    def unreadable(_file: Path) -> None:
        raise PermissionError(13, "in use")

    monkeypatch.setattr(program, "load_agent_settings", unreadable)
    assert program.main(["--data-dir", str(data)], outside()) == 1
    assert "the settings file" in capsys.readouterr().err


def test_a_data_folder_inside_the_legacy_bots_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    words = ["--data-dir", str(tmp_path / "bot" / "data"), "--legacy-settings", str(tmp_path / "bot")]
    assert program.main(words, outside()) == 1
    assert "legacy bot's folder" in capsys.readouterr().err
    assert not (tmp_path / "bot").exists()


def test_a_recording_is_played_in_place_of_the_game(tmp_path: Path, run: Run):
    data, played = data_dir(tmp_path), recording(tmp_path / "round")

    def watch_and_stop() -> None:
        address = run.address()
        try:
            until(lambda: json.loads(ask(address, "/v1/status")[1]).get("state") == "idle")
        finally:
            signal.raise_signal(signal.SIGINT)

    def no_window(_title: str) -> None:
        raise AssertionError("the real capture was opened")

    made = dataclasses.replace(outside(), open_capture=no_window)
    assert run.main(["--data-dir", str(data), "--replay", str(played)], watch_and_stop, made) == 0
    assert run.agent is not None
    assert run.agent.context.capture.sessions >= 1


def test_the_images_threads_are_limited_and_logged(tmp_path: Path, run: Run):
    data, threads = data_dir(tmp_path, "image_threads = 1"), cv2.getNumThreads()

    def interrupt() -> None:
        run.address()
        signal.raise_signal(signal.SIGINT)

    try:
        assert run.main(["--data-dir", str(data)], interrupt) == 0
        assert cv2.getNumThreads() == 1
    finally:
        cv2.setNumThreads(threads)
    [started] = [line for line in logged(data) if line["event"] == "agent.starting"]
    assert started["image_threads"] == 1


def test_a_recording_is_played_only_when_nothing_can_be_pressed(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    data = data_dir(tmp_path, "watch_only = false")
    assert program.main(["--data-dir", str(data), "--replay", str(recording(tmp_path / "round"))], outside()) == 1
    assert "watch-only" in capsys.readouterr().err
    (data / "settings.toml").unlink()
    assert program.main(["--data-dir", str(data), "--replay", str(tmp_path / "none")], outside()) == 1
    assert "recording" in capsys.readouterr().err


def test_a_driver_that_cannot_be_used_is_a_failure_to_start(tmp_path: Path):
    data = data_dir(tmp_path, "watch_only = false")

    def no_driver() -> None:
        raise InputBackendError("the Interception driver is not usable")

    made = Outside(prepare=lambda: None, open_capture=lambda _title: None, open_input=no_driver)  # type: ignore[arg-type]
    assert program.main(["--data-dir", str(data)], made) == 1
    assert logged(data)[-1]["event"] == "agent.start_failed"
    assert own_threads() == []


def test_the_log_of_the_run_before_is_kept(tmp_path: Path):
    data = data_dir(tmp_path, "watch_only = false")

    def no_driver() -> None:
        raise InputBackendError("the Interception driver is not usable")

    made = Outside(prepare=lambda: None, open_input=no_driver)  # type: ignore[arg-type]
    for _ in range(2):
        program.main(["--data-dir", str(data)], made)
    assert [line["event"] for line in logged(data)] == ["agent.start_failed"] * 2
