"""The program itself, from its command line to its exit code, in a folder of the test's own."""

import json
import logging
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import structlog
from agent_rig import ask, command, free_port, own_threads, until
from conftest import TOKEN, Store
from maple_agent import program
from maple_agent.bootstrap import Agent, Outside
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


def data_dir(folder: Path, text: str = "") -> tuple[Path, int]:
    port = free_port()
    data = folder / "data"
    data.mkdir()
    (data / "settings.toml").write_text(f'{text}\n[api]\nport = {port}\ntoken = "env:API"\n', encoding="utf-8")
    return data, port


def test_the_program_runs_beside_a_legacy_bot_until_the_stop_command(tmp_path: Path):
    data, port = data_dir(tmp_path)
    legacy = tmp_path / "legacy"
    (legacy / ".settings").mkdir(parents=True)
    shutil.copy(LEGACY, legacy / ".settings" / "config.json")
    before = {path: path.stat().st_mtime_ns for path in legacy.rglob("*")}
    states: list[str] = []

    def stop_it() -> None:
        address = ("127.0.0.1", port)

        def answers() -> bool:
            try:
                code, body = ask(address, "/v1/status")
            except OSError:
                return False
            if code == 200:
                states.append(json.loads(body)["state"])
            return code == 200

        until(answers)
        ask(address, "/v1/commands", command(BotCommand.STOP).model_dump(mode="json"))

    person = threading.Thread(target=stop_it)
    person.start()
    code = program.main(["--data-dir", str(data), "--legacy-settings", str(legacy)], outside())
    person.join(20.0)
    assert (code, states[-1]) == (0, "client_closed")
    assert own_threads() == []
    assert {path: path.stat().st_mtime_ns for path in legacy.rglob("*")} == before
    lines = [json.loads(line) for line in (data / "logs" / "agent.log").read_text(encoding="utf-8").splitlines()]
    [started] = [line for line in lines if line["event"] == "agent.starting"]
    assert (started["watch_only"], started["input_backend"], started["api_port"]) == (True, "none", port)
    assert started["legacy_preset_count"] == 2
    assert lines[-1]["event"] == "agent.stopped"
    assert "MadeUpName" not in json.dumps(lines)


def test_ctrl_c_ends_it_cleanly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data, _port = data_dir(tmp_path)
    start = Agent.start

    def start_and_interrupt(agent: Agent) -> None:
        start(agent)
        raise KeyboardInterrupt

    monkeypatch.setattr(Agent, "start", start_and_interrupt)
    assert program.main(["--data-dir", str(data)], outside()) == 0
    assert own_threads() == []


def test_settings_that_are_wrong_end_it_before_anything_is_made(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    data, _port = data_dir(tmp_path, "watch_only = 'false'")
    assert program.main(["--data-dir", str(data)], outside()) == 1
    assert "watch_only" in capsys.readouterr().err
    assert not (data / "logs").exists()
    new = tmp_path / "new"
    assert program.main(["--data-dir", str(new), "--settings", str(tmp_path / "none.toml")], outside()) == 1
    assert "no settings file" in capsys.readouterr().err
    assert not new.exists()


def test_a_data_folder_inside_the_legacy_bots_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    words = ["--data-dir", str(tmp_path / "bot" / "data"), "--legacy-settings", str(tmp_path / "bot")]
    assert program.main(words, outside()) == 1
    assert "legacy bot's folder" in capsys.readouterr().err
    assert not (tmp_path / "bot").exists()


def test_a_driver_that_cannot_be_used_is_a_failure_to_start(tmp_path: Path):
    data, _port = data_dir(tmp_path, "watch_only = false")

    def no_driver() -> None:
        raise InputBackendError("the Interception driver is not usable")

    made = Outside(prepare=lambda: None, open_capture=lambda _title: None, open_input=no_driver)  # type: ignore[arg-type]
    assert program.main(["--data-dir", str(data)], made) == 1
    assert "agent.start_failed" in (data / "logs" / "agent.log").read_text(encoding="utf-8")
    assert own_threads() == []


def test_the_log_of_the_run_before_is_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data, _port = data_dir(tmp_path)
    monkeypatch.setattr(program, "_run", lambda agent: program._log_start(agent) or 0)
    for _ in range(2):
        assert program.main(["--data-dir", str(data)], outside()) == 0
    log = (data / "logs" / "agent.log").read_text(encoding="utf-8")
    assert log.count('"agent.starting"') == 2
