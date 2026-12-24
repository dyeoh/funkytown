"""The API token's command line, for a machine without a UI."""

import logging
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import Store
from maple_agent.api import token_cli
from maple_agent.api.tokens import fingerprint
from maple_core.logging import RingBufferHandler
from maple_core.secrets import EnvStore, SecretResolver

OLD = "test-token-0123456789-0123456789-abcdef"


@pytest.fixture
def quiet(written: Any) -> Iterator[None]:
    """The logs, checked to be empty at the end, those of the root logger included."""
    ring = RingBufferHandler()
    logging.getLogger().addHandler(ring)
    yield
    logging.getLogger().removeHandler(ring)
    assert written.lines == []
    assert ring.tail(10) == []


def command(store: Store, folder: Path, *words: str) -> int:
    return token_cli.main([*words, "--data-dir", str(folder), "--ref", "env:API"], lambda _: SecretResolver([store]))


@pytest.mark.usefixtures("quiet")
def test_the_command_line_shows_and_replaces(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    store = Store(OLD)
    assert command(store, tmp_path, "fingerprint") == 0
    assert capsys.readouterr() == (f"{fingerprint(OLD)}\n", "")
    assert command(store, tmp_path, "show") == 0
    assert capsys.readouterr() == (f"{OLD}\n", "")
    assert command(store, tmp_path, "new") == 0
    [new] = store.written
    assert capsys.readouterr() == (f"{new}\n", "")
    assert new != OLD


@pytest.mark.usefixtures("quiet")
def test_the_command_line_makes_no_token_unasked_and_repeats_no_text_of_the_store(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    store = Store(None)
    for verb in ("fingerprint", "show"):
        assert command(store, tmp_path, verb) == 1
        out, err = capsys.readouterr()
        assert (out, "no token yet" in err) == ("", True)
    store.error = OSError(5, "half-of-the-secret")
    for verb in ("fingerprint", "show"):
        assert command(store, tmp_path, verb) == 1
        out, err = capsys.readouterr()
        assert (out, "OSError" in err, "half" in err) == ("", True, False)
    assert store.written == []


@pytest.mark.usefixtures("quiet")
@pytest.mark.parametrize("verb", ["show", "fingerprint"])
def test_what_is_stored_and_is_no_token_is_not_printed(tmp_path: Path, capsys: pytest.CaptureFixture[str], verb: str):
    store = Store("a-password-put-here-by-mistake!")
    assert command(store, tmp_path, verb) == 1
    out, err = capsys.readouterr()
    assert (out, "no usable token" in err, "password" in err) == ("", True, False)
    assert command(store, tmp_path, "new") == 0  # which is how it is put right
    assert command(store, tmp_path, verb) == 0


@pytest.mark.usefixtures("quiet")
def test_a_store_that_takes_nothing_is_said_and_the_old_token_stays(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    store = Store(OLD)
    store.refuses = True
    assert command(store, tmp_path, "new") == 1
    assert capsys.readouterr() == ("", "the new token could not be stored (PermissionError 13)\n")
    words = ["new", "--data-dir", str(tmp_path), "--ref", "env:API"]
    assert token_cli.main(words, lambda _: SecretResolver([EnvStore({"API": OLD})])) == 1
    assert "the environment is read-only" in capsys.readouterr().err
    assert store.token == OLD


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")
@pytest.mark.usefixtures("quiet")
def test_a_damaged_token_is_said_and_only_new_replaces_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    words = ["--data-dir", str(tmp_path)]
    assert token_cli.main(["new", *words]) == 0
    [path] = (tmp_path / "secrets").glob("*.bin")
    damaged = path.read_bytes()[:-10]
    path.write_bytes(damaged)
    capsys.readouterr()
    for verb in ("show", "fingerprint"):
        assert token_cli.main([verb, *words]) == 1
        out, err = capsys.readouterr()
        assert (out, "cannot be read" in err) == ("", True)
    assert path.read_bytes() == damaged
    assert token_cli.main(["new", *words]) == 0
    new = capsys.readouterr().out
    assert token_cli.main(["show", *words]) == 0
    assert capsys.readouterr().out == new


@pytest.mark.usefixtures("quiet")
def test_without_a_folder_it_looks_in_the_agents_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setenv("MAPLE_DATA_DIR", str(tmp_path))
    asked: list[Path] = []

    def resolver(folder: Path) -> SecretResolver:
        asked.append(folder)
        return SecretResolver([Store(OLD)])

    assert token_cli.main(["show", "--ref", "env:API"], resolver) == 0
    assert (asked, capsys.readouterr().out) == ([tmp_path], f"{OLD}\n")


def test_without_a_folder_and_without_an_agents_own_it_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setenv("MAPLE_DATA_DIR", str(tmp_path / "none"))
    with pytest.raises(SystemExit):
        token_cli.main(["show"])
    assert "MAPLE_DATA_DIR names a folder that is not there" in capsys.readouterr().err
    monkeypatch.delenv("MAPLE_DATA_DIR")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "none"))
    with pytest.raises(SystemExit):
        token_cli.main(["show"])
    assert "has not run here" in capsys.readouterr().err
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    with pytest.raises(SystemExit):
        token_cli.main(["show"])
    assert "is needed" in capsys.readouterr().err


@pytest.mark.parametrize(
    "words",
    [
        ["other", "--data-dir", "."],
        ["show", "--data-dir", "no/such"],
        ["show", "--data-dir", ".", "--ref", OLD],
        [OLD, "--data-dir", "."],
        ["show", OLD, "--data-dir", "."],
        ["show", "--data-dir", OLD],
        ["show", "--data-dir", ".", f"--{OLD}"],
    ],
)
def test_a_command_line_that_makes_no_sense_is_refused(words: list[str], capsys: pytest.CaptureFixture[str]):
    with pytest.raises(SystemExit) as ended:
        token_cli.main(words)
    assert ended.value.code == 2
    out, err = capsys.readouterr()
    assert (out, OLD in err, "usage: " in err) == ("", False, True)
