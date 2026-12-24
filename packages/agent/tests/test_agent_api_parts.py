"""The parts of the local API without a network: settings, files, version, memory, metrics, throttle, routing."""

import json
import math
import os
import subprocess
import sys
from datetime import UTC, datetime
from email.message import Message
from pathlib import Path
from typing import Any

import pytest
from maple_agent.api import ApiLimits, ApiSettings, DebugFiles, MemoryReader, Metric, read_version
from maple_agent.api.auth import TokenGate
from maple_agent.api.handlers import Handlers
from maple_agent.api.machine import MB, Usage, by_program
from maple_agent.api.metrics import render
from maple_agent.api.router import Router
from maple_agent.api.throttle import Throttle
from maple_agent.api.tokens import MIN_TOKEN_LENGTH, UNUSABLE, TokenError, usable
from maple_agent.api.version import git_revision
from maple_contracts.api.v1 import AGENT_API_V1, MemoryResponse
from maple_core.errors import SettingsError
from maple_core.settings import load_settings, write_toml
from maple_core.timing import FakeClock
from pydantic import BaseModel, ValidationError

NOW = datetime(2026, 12, 24, tzinfo=UTC)


class Agent(BaseModel):
    """As the agent's settings will hold the API's."""

    api: ApiSettings = ApiSettings()


# --- settings and limits --------------------------------------------------------------


def test_by_default_only_this_machine_can_connect():
    assert ApiSettings().bind_host.is_loopback
    assert ApiSettings().port not in {8377, 8378, 8001}


def test_settings_come_from_the_file_and_the_environment(tmp_path: Path):
    environ = {"MAPLE_API__BIND_HOST": "10.0.100.10", "MAPLE_API__PORT": "9000"}
    settings = load_settings(Agent, None, environ=environ)
    assert (str(settings.api.bind_host), settings.api.port) == ("10.0.100.10", 9000)
    write_toml(settings, tmp_path / "agent.toml")
    assert load_settings(Agent, tmp_path / "agent.toml", environ={}) == settings


@pytest.mark.parametrize(
    ("name", "value"),
    [("bind_host", "localhost"), ("bind_host", ""), ("port", 70000), ("port", -1), ("port", 0), ("host", "x")],
)
def test_settings_that_make_no_sense_are_refused(name: str, value: object):
    with pytest.raises(SettingsError, match=f"api.{name}"):
        load_settings(Agent, None, environ={}, cli={f"api.{name}": value})


@pytest.mark.parametrize(
    "name",
    [
        *("", "*", "*.nord", "a.nord:7777", "http://a.nord", "a b", "a..nord", ".nord", "a.", "-a", "a-", "a_b"),
        *("é.nord", "a\n", "a" * 64, ".".join(["a" * 60] * 5)),
    ],
)
def test_an_allowed_host_is_a_plain_host_name(name: str):
    with pytest.raises(SettingsError, match=r"api\.allowed_hosts"):
        load_settings(Agent, None, environ={}, cli={"api.allowed_hosts": ["fine.nord", name]})


def test_allowed_hosts_come_from_the_file_in_lower_case(tmp_path: Path):
    assert ApiSettings().allowed_hosts == ()
    (tmp_path / "agent.toml").write_text('[api]\nallowed_hosts = ["My-PC.nord", "vm1"]\n', encoding="utf-8")
    settings = load_settings(Agent, tmp_path / "agent.toml", environ={})
    assert settings.api.allowed_hosts == ("my-pc.nord", "vm1")
    write_toml(settings, tmp_path / "again.toml")
    assert load_settings(Agent, tmp_path / "again.toml", environ={}) == settings


def test_a_token_in_place_of_its_reference_is_refused_and_not_repeated():
    with pytest.raises(SettingsError) as raised:
        load_settings(Agent, None, environ={}, cli={"api.token": "0123456789abcdef"})
    assert "0123456789abcdef" not in str(raised.value)
    with pytest.raises(ValidationError) as direct:
        ApiSettings(token="0123456789abcdef")
    assert "0123456789abcdef" not in str(direct.value)


@pytest.mark.parametrize("wrong", [{"connections": 0}, {"send_s": math.nan}, {"close_s": math.inf}, {"look_s": -1.0}])
def test_limits_are_positive_and_finite(wrong: dict[str, Any]):
    with pytest.raises(ValueError, match="positive"):
        ApiLimits(**wrong)


# --- the token ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "token",
    ["", "x" * (MIN_TOKEN_LENGTH - 1), "x" * 40 + "\n", "a" + "=" * 40, "x" * 40 + "=", "x" * 40 + " y", "é" * 40],
)
def test_a_token_that_is_weak_or_does_not_fit_a_header_is_refused_and_not_repeated(token: str):
    with pytest.raises(TokenError) as raised:
        usable(token)
    assert raised.value.reason == UNUSABLE
    assert not token or token not in str(raised.value)


def test_the_name_of_the_header_is_read_in_any_case_and_a_folded_value_is_not_taken():
    clock = FakeClock()
    gate = TokenGate("t" * 40, lambda: "t" * 40, Throttle(clock), clock, 3.0)
    for name, value, admitted in (
        ("authorization", "Bearer " + "t" * 40, True),
        ("Authorization", "Bearer\r\n " + "t" * 40, False),
        ("Authorization", "Bearer " + "t" * 40 + "\n", False),
    ):
        headers = Message()
        headers[name] = value
        assert (gate.admits(headers) == 1) is admitted


# --- routing --------------------------------------------------------------------------


def test_every_route_has_a_handler_and_nothing_else_is_served():
    table = Handlers(None, ApiLimits()).table()  # type: ignore[arg-type]
    assert set(table) == {(route.method, route.path) for route in AGENT_API_V1}
    Router(table)
    with pytest.raises(ValueError, match="differ"):
        Router({**table, ("GET", "/v1/extra"): table["GET", "/v1/health"]})
    with pytest.raises(ValueError, match="/v1/health"):
        Router({key: handler for key, handler in table.items() if key[1] != "/v1/health"})


# --- the debug files ------------------------------------------------------------------


def make(path: Path, *names: str) -> None:
    path.mkdir(parents=True)
    for name in names:
        (path / name).write_bytes(b"x")


def test_the_listing_is_what_the_legacy_page_shows_less_what_no_route_can_name(tmp_path: Path):
    make(tmp_path / "debug" / "sessions", "b_session.log", "a_session.log", "x.exe", "with space.log", ".hidden.log")
    make(tmp_path / "debug" / "empty")
    make(tmp_path / "debug" / "20261224_round.tmp", "1.png")  # a recording that is still being written
    make(tmp_path / "minigames" / "r1", "frames.npz", "log.jsonl", "a.json", "a.jpg")
    (tmp_path / "debug" / "loose.png").write_bytes(b"x")
    files = DebugFiles(
        {"debug": tmp_path / "debug", "captcha": tmp_path / "missing", "minigame": tmp_path / "minigames"}
    )
    assert files.listing().folders == {
        "debug/empty": [],
        "debug/sessions": ["a_session.log", "b_session.log"],
        "minigame/r1": ["a.jpg", "a.json", "frames.npz", "log.jsonl"],
    }
    assert files.open("debug", "20261224_round.tmp", "1.png") is None
    assert files.open("debug", "sessions", "x.exe") is None
    opened = files.open("debug", "sessions", "a_session.log")
    assert opened is not None
    with opened.file as file:
        assert (file.read(), opened.size) == (b"x", 1)


@pytest.mark.skipif(sys.platform != "win32", reason="a junction is a Windows thing")
def test_a_junction_out_of_the_folders_is_not_followed(tmp_path: Path):
    make(tmp_path / "secrets" / "inner", "token.log")
    make(tmp_path / "debug" / "a", "1.log")
    for link, target in (("b", "secrets/inner"), ("a/c.log", "secrets")):
        made = ("cmd", "/c", "mklink", "/J", str(tmp_path / "debug" / link), str(tmp_path / target))
        subprocess.run(made, check=True, capture_output=True, timeout=30)
    assert (tmp_path / "debug" / "b" / "token.log").exists()  # Windows itself follows it
    files = DebugFiles({"debug": tmp_path / "debug"})
    assert files.listing().folders == {"debug/a": ["1.log"]}
    assert files.open("debug", "b", "token.log") is None


@pytest.mark.parametrize("swap_the_folder", [False, True])
def test_a_file_swapped_between_the_look_and_the_opening_is_not_served(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, swap_the_folder: bool
):
    make(tmp_path / "debug" / "a", "1.log")
    make(tmp_path / "other", "1.log")
    really_open = os.open

    def swap_first(path: str, flags: int) -> int:
        if swap_the_folder:
            (tmp_path / "debug" / "a").rename(tmp_path / "gone")
            (tmp_path / "other").rename(tmp_path / "debug" / "a")
        else:
            (tmp_path / "other" / "1.log").replace(path)
        return really_open(path, flags)

    monkeypatch.setattr(os, "open", swap_first)
    assert DebugFiles({"debug": tmp_path / "debug"}).open("debug", "a", "1.log") is None


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no pipes among its files")
def test_a_pipe_is_not_a_file_and_nobody_waits_for_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    make(tmp_path / "debug" / "a", "1.log")
    os.mkfifo(tmp_path / "debug" / "a" / "2.log")
    files = DebugFiles({"debug": tmp_path / "debug"})
    assert files.listing().folders == {"debug/a": ["1.log"]}
    really_open = os.open

    def swap_first(path: str, flags: int) -> int:
        (tmp_path / "debug" / "a" / "2.log").replace(path)
        return really_open(path, flags)

    monkeypatch.setattr(os, "open", swap_first)
    assert files.open("debug", "a", "1.log") is None


@pytest.mark.parametrize(("limit", "names", "truncated"), [(5, 2, True), (6, 3, False), (3, 0, True), (2, 1, True)])
def test_a_listing_is_cut_at_its_limit_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: int, names: int, truncated: bool
):
    make(tmp_path / "debug" / "a", "1.log")
    make(tmp_path / "debug" / "b", "1.log", "2.log", "3.log")
    monkeypatch.setattr("maple_agent.api.files.MAX_LISTED", limit)
    listing = DebugFiles({"debug": tmp_path / "debug"}).listing()
    assert listing.truncated is truncated
    listed = listing.folders.get("debug/b", listing.folders["debug/a"])
    assert len(listed) == names


def test_a_file_that_cannot_be_opened_is_not_there(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    make(tmp_path / "debug" / "a", "1.log")
    monkeypatch.setattr(os, "open", lambda *_args: (_ for _ in ()).throw(PermissionError()))
    assert DebugFiles({"debug": tmp_path / "debug"}).open("debug", "a", "1.log") is None


@pytest.mark.skipif(sys.platform == "win32", reason="making a symbolic link needs a right on Windows")
def test_a_link_out_of_the_folders_is_not_followed(tmp_path: Path):
    make(tmp_path / "secrets", "token.log")
    make(tmp_path / "debug" / "a")
    (tmp_path / "debug" / "a" / "token.log").symlink_to(tmp_path / "secrets" / "token.log")
    (tmp_path / "debug" / "b").symlink_to(tmp_path / "secrets")
    files = DebugFiles({"debug": tmp_path / "debug"})
    assert files.listing().folders == {"debug/a": []}
    assert files.open("debug", "a", "token.log") is None
    assert files.open("debug", "b", "token.log") is None


def test_a_root_is_a_plain_name(tmp_path: Path):
    with pytest.raises(ValidationError):
        DebugFiles({"../x": tmp_path})


# --- the version ----------------------------------------------------------------------


def test_a_deployed_agent_reports_its_stamp(tmp_path: Path):
    stamp = {"version": "2.0.0", "commit": "060744bd", "deployed_at": "2026-12-24T03:00:00Z", "files": ["a.py"]}
    # Windows PowerShell starts the file with a byte-order mark
    (tmp_path / "build_stamp.json").write_bytes(b"\xef\xbb\xbf" + json.dumps(stamp).encode())
    version = read_version(tmp_path, NOW)
    assert (version.package, version.version, version.git_sha) == ("maple-agent", "2.0.0", "060744bd")
    assert version.build is not None
    assert version.build.files == ("a.py",)


@pytest.mark.parametrize(
    "text",
    [
        b'{"version": ',
        b'["not", "a", "stamp"]',
        b'{"version": "1"}',
        b"\xff\xfe\xff",
        b'{"version": "1", "commit": "c", "built_at": "private words"}',
        b'{"version": "1", "commit": "' + b"c" * 1024 * 1024 + b'"}',
    ],
)
def test_a_damaged_stamp_is_no_stamp_and_is_logged(tmp_path: Path, text: bytes, written: Any):
    (tmp_path / "build_stamp.json").write_bytes(text)
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.37.0"\n', encoding="utf-8")
    version = read_version(tmp_path, NOW)
    assert (version.version, version.build) == ("1.37.0", None)
    assert "api.build_stamp_unreadable" in written.lines[0]
    assert "private words" not in written.lines[0].split("Traceback")[0]


def test_a_checkout_reports_its_commit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    done = subprocess.CompletedProcess((), 0, stdout="060744bd\n")
    monkeypatch.setattr(subprocess, "run", lambda *_args, **_kwargs: done)
    assert read_version(tmp_path, NOW).git_sha == "060744bd"
    (tmp_path / "pyproject.toml").write_text("[project", encoding="utf-8")
    assert read_version(tmp_path, NOW).version  # damaged: the package's own


def test_without_git_there_is_no_commit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def missing(*_args: object, **_kwargs: object) -> None:
        raise FileNotFoundError("git")

    monkeypatch.setattr(subprocess, "run", missing)
    assert git_revision(tmp_path) is None
    monkeypatch.setattr(subprocess, "run", lambda *_args, **_kwargs: subprocess.CompletedProcess((), 128, stdout=""))
    assert git_revision(tmp_path) is None


# --- the machine's memory -------------------------------------------------------------


def test_programs_are_added_up_by_name_and_ranked_by_what_they_were_promised():
    usages = [Usage("a.exe", MB, 2 * MB), Usage("b.exe", 5 * MB, 3 * MB), Usage("a.exe", MB, 2 * MB)]
    assert [(entry.name, entry.processes, entry.working_set_mb, entry.private_mb) for entry in by_program(usages)] == [
        ("a.exe", 2, 2, 4),
        ("b.exe", 1, 5, 3),
    ]
    assert by_program([Usage("\udc80.exe", 0, 0)])[0].name == "?.exe"


def test_a_reading_is_kept_for_a_second_whoever_asks():
    clock = FakeClock()
    looks: list[float] = []

    def look() -> MemoryResponse:
        looks.append(clock.now())
        return MemoryResponse(memory=None, processes=by_program(Usage(f"{n}.exe", 0, n * MB) for n in range(9)))

    reader = MemoryReader(look, clock)
    assert [len(reader.read(top).processes) for top in (3, 50, 1)] == [3, 9, 1]
    clock.advance(1.0)
    assert reader.read(1).processes[0].name == "8.exe"
    assert looks == [0.0, 1.0]


@pytest.mark.skipif(sys.platform != "win32", reason="reads the Windows API")
def test_this_machines_memory_can_be_read():
    read = MemoryReader().read(3)
    assert read.memory is not None
    assert 0 < read.memory.free_mb < read.memory.total_mb <= read.memory.commit_limit_mb
    assert len(read.processes) == 3
    assert read.processes[0].private_mb >= read.processes[2].private_mb


@pytest.mark.skipif(sys.platform == "win32", reason="what other systems answer")
def test_elsewhere_there_is_no_reading():
    read = MemoryReader().read(3)
    assert (read.memory, read.processes) == (None, [])


# --- metrics and throttle -------------------------------------------------------------


def test_metrics_of_one_name_stand_together_with_their_labels_escaped():
    text = render(
        [
            Metric("a_ms", "How\nlong", 1, (("path", 'x"\\\n'), ("n", "1"))),
            Metric("b_total", "Count", 2, kind="counter"),
            Metric("a_ms", "How\nlong", float("inf"), (("path", "y"),)),
        ]
    )
    assert text.splitlines() == [
        "# HELP a_ms How\\nlong",
        "# TYPE a_ms gauge",
        'a_ms{path="x\\"\\\\\\n",n="1"} 1.0',
        'a_ms{path="y"} +Inf',
        "# HELP b_total Count",
        "# TYPE b_total counter",
        "b_total 2.0",
    ]
    assert render([]) == ""
    assert render([Metric("a", "", float("-inf")), Metric("b", "", float("nan"))]).count("a -Inf\n") == 1
    assert "b NaN\n" in render([Metric("b", "", float("nan"))])


@pytest.mark.parametrize(
    ("name", "labels"),
    [
        ("a-b", ()),
        ("1a", ()),
        ("", ()),
        ("a\n", ()),
        ("a", (("b:c", ""),)),
        ("a", (("__b", ""),)),
        ("a", (("b", ""),) * 2),
    ],
)
def test_a_metric_that_prometheus_would_not_read_cannot_be_made(name: str, labels: tuple[tuple[str, str], ...]):
    with pytest.raises(ValueError, match="label"):
        Metric(name, "", 1, labels)


def test_metrics_of_one_name_agree_on_what_they_are():
    for other in (Metric("a", "other", 1), Metric("a", "help", 1, kind="counter")):
        with pytest.raises(ValueError, match="differ"):
            render([Metric("a", "help", 1), other])


def test_a_throttled_line_comes_once_a_minute_with_the_count():
    clock = FakeClock()
    throttle = Throttle(clock)
    assert [throttle.count("a") for _ in range(4)] == [1, 0, 0, 0]
    assert throttle.count("b") == 1
    clock.advance(60.0)
    assert throttle.count("a") == 4
