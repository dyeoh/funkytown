"""The hook entry points: each passes a clean case and names a seeded fault."""

from __future__ import annotations

import io
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from maple_devtools.hooks import commit_msg, lint_edit

RUFF_TOML = '[lint]\nselect = ["F401", "RUF052"]\npreview = true\nexplicit-preview-rules = true\n'
CLEAN = '"""Clean."""\n\n\ndef total(values: list[int]) -> int:\n    """Sum."""\n    return sum(values)\n'


# --- commit messages --------------------------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "feat(devtools): cap private methods per class\n",
        "docs: say what a hook does\n\nA body may be as long as it likes, and on any line.\n",
        "fix(detection)!: drop the old tracker\n",
        "feat(detection): captcha networks on 37 real strips (#56)\n",
        "# a comment git strips\n\nci: run the checks on pull requests\n",
        "Merge main (#59) into develop\n",
        'Revert "feat(core): add a bus"\n',
        "fixup! feat(core): add a bus\n",
        "bump: version 1.36.0 → 1.37.0\n",
        "",
    ],
)
def test_a_conventional_or_git_made_message_passes(message: str):
    assert commit_msg.problems(message) == []


@pytest.mark.parametrize(
    ("message", "problem"),
    [
        ("Add the hooks\n", "must read `<type>(<scope>): <subject>`"),
        ("feat(devtools) cap methods\n", "must read"),
        ("feat(Dev Tools): cap methods\n", "must read"),
        ("feature(devtools): cap methods\n", "`feature` is not a commit type"),
        ("feat(devtools): " + "x" * 51 + "\n", "the subject is 51 characters; keep it to 50"),
    ],
)
def test_a_message_that_breaks_the_format_is_found(message: str, problem: str):
    assert problem in "\n".join(commit_msg.problems(message))


def test_the_hook_reads_the_message_file_and_fails_on_a_bad_one(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    message = tmp_path / "COMMIT_EDITMSG"
    message.write_text("docs: fine\n", encoding="utf-8")
    assert commit_msg.main([str(message)]) == 0

    message.write_text("wip\n", encoding="utf-8")
    assert commit_msg.main([str(message)]) == 1
    assert "must read" in capsys.readouterr().err


def test_without_a_file_or_a_range_the_command_refuses():
    with pytest.raises(SystemExit):
        commit_msg.main([])


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_a_range_checks_every_commit_but_merges(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
):
    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "base")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    git("commit", "-q", "--allow-empty", "-m", "chore: start")
    git("commit", "-q", "--allow-empty", "-m", "feat(core): a good one")
    git("commit", "-q", "--allow-empty", "-m", "a bad one")
    monkeypatch.chdir(tmp_path)

    assert [message.strip() for _, message in commit_msg.messages_in_range("HEAD~2..HEAD", tmp_path)] == [
        "a bad one",
        "feat(core): a good one",
    ]
    assert commit_msg.main(["--range", "HEAD~2..HEAD"]) == 1
    assert "`a bad one`" in capsys.readouterr().err
    assert commit_msg.main(["--range", "HEAD~2..HEAD~1"]) == 0


# --- lint after an agent's edit ---------------------------------------------------------


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository with a packages/ruff.toml and one clean module."""
    (tmp_path / "packages/demo/src/maple_demo").mkdir(parents=True)
    (tmp_path / "packages/ruff.toml").write_text(RUFF_TOML, encoding="utf-8")
    (tmp_path / "packages/demo/src/maple_demo/work.py").write_text(CLEAN, encoding="utf-8", newline="\n")
    return tmp_path


def _hook(path: Path | str) -> tuple[int, str]:
    payload = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": str(path)}})
    stderr = io.StringIO()
    code = lint_edit.main(io.StringIO(payload), stderr)
    return code, stderr.getvalue()


def test_a_clean_file_passes_silently(repo: Path):
    assert _hook(repo / "packages/demo/src/maple_demo/work.py") == (0, "")


def test_a_lint_finding_goes_back_to_the_agent_with_exit_code_two(repo: Path):
    work = repo / "packages/demo/src/maple_demo/work.py"
    work.write_text(
        "import os\n\n\ndef f(x: int) -> int:\n    _y = x + 1\n    return _y\n", encoding="utf-8", newline="\n"
    )
    code, err = _hook(work)
    assert code == 2
    assert "packages/demo/src/maple_demo/work.py:1:8: F401" in err.replace("\\", "/")
    assert "RUF052" in err


def test_an_unformatted_file_is_reported(repo: Path):
    work = repo / "packages/demo/src/maple_demo/work.py"
    work.write_text('"""Messy."""\nVALUE=( 1 )\n', encoding="utf-8", newline="\n")
    code, err = _hook(work)
    assert code == 2
    assert "not formatted; run `uv run ruff format packages/demo/src/maple_demo/work.py`" in err


def test_files_outside_packages_and_other_files_are_left_alone(repo: Path):
    legacy = repo / "src/common/old.py"
    legacy.parent.mkdir(parents=True)
    legacy.write_text("import os\n", encoding="utf-8")
    notes = repo / "packages/demo/README.md"
    notes.write_text("# demo\n", encoding="utf-8")
    assert _hook(legacy) == (0, "")
    assert _hook(notes) == (0, "")
    assert _hook(repo / "packages/demo/src/maple_demo/gone.py") == (0, "")


@pytest.mark.parametrize("payload", ["{}", "[]", '{"tool_input": "x"}', '{"tool_input": {"file_path": 3}}'])
def test_input_without_a_path_is_ignored(payload: str):
    assert lint_edit.main(io.StringIO(payload), io.StringIO()) == 0


def test_input_that_is_not_json_is_a_hook_error():
    stderr = io.StringIO()
    assert lint_edit.main(io.StringIO("not json"), stderr) == 1
    assert "not JSON" in stderr.getvalue()
