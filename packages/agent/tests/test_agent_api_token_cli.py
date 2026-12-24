"""The API token's command line, for a machine without a UI."""

import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import Store
from maple_agent.api import token_cli
from maple_agent.api.tokens import fingerprint
from maple_core.logging import RingBufferHandler
from maple_core.secrets import SecretResolver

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


@pytest.mark.parametrize(
    "words",
    [
        ["show"],
        ["other", "--data-dir", "."],
        ["show", "--data-dir", "no/such"],
        ["show", "--data-dir", ".", "--ref", OLD],
    ],
)
def test_a_command_line_that_makes_no_sense_is_refused(words: list[str], capsys: pytest.CaptureFixture[str]):
    with pytest.raises(SystemExit) as ended:
        token_cli.main(words)
    assert ended.value.code == 2
    assert OLD not in capsys.readouterr().err
