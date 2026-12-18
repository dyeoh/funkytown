"""The hook entry points: each passes a clean case and names a seeded fault."""

from __future__ import annotations

import io
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from maple_devtools.hooks import commit_msg, install, lint_edit, staged
from maple_devtools.hooks.tools import ToolError

RUFF_TOML = '[lint]\nselect = ["F401", "RUF052"]\npreview = true\nexplicit-preview-rules = true\n'
CLEAN = '"""Clean."""\n\n\ndef total(values: list[int]) -> int:\n    """Sum."""\n    return sum(values)\n'
UNUSED_IMPORT = CLEAN.replace('"""\n\n\n', '"""\n\nimport os\n\n\n', 1)
LFS_PRE_PUSH = (
    "#!/bin/sh\n"
    'command -v git-lfs >/dev/null 2>&1 || { printf >&2 "\\n%s\\n\\n" "This repository is configured for Git LFS '
    "but 'git-lfs' was not found on your path.\"; exit 2; }\n"
    'git lfs pre-push "$@"\n'
)
NEEDS_GIT = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def _git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=check)


def _write(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    """An empty git repository with a packages/ruff.toml and one commit."""
    _git(tmp_path, "init", "-q", "-b", "work")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "t")
    _git(tmp_path, "config", "core.autocrlf", "false")
    _write(tmp_path, "packages/ruff.toml", RUFF_TOML)
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "chore: start", "--no-verify")
    return tmp_path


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


@NEEDS_GIT
def test_a_range_checks_every_commit_but_merges(
    git_repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
):
    _git(git_repo, "commit", "-q", "--allow-empty", "-m", "feat(core): a good one")
    _git(git_repo, "commit", "-q", "--allow-empty", "-m", "a bad one")
    monkeypatch.chdir(git_repo)

    assert [message.strip() for _, message in commit_msg.messages_in_range("HEAD~2..HEAD", git_repo)] == [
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


# --- pre-commit: the staged files -------------------------------------------------------

MODULE = "packages/demo/src/maple_demo/work.py"


def _stage(root: Path, relative: str, text: str) -> None:
    _write(root, relative, text)
    _git(root, "add", relative)


@NEEDS_GIT
def test_nothing_staged_or_a_clean_file_passes(git_repo: Path):
    assert staged.main(git_repo) == 0
    _stage(git_repo, MODULE, CLEAN)
    assert staged.problems(git_repo) == []


@NEEDS_GIT
def test_a_staged_lint_or_format_fault_blocks_the_commit(git_repo: Path, capsys: pytest.CaptureFixture[str]):
    _stage(git_repo, MODULE, UNUSED_IMPORT)
    _stage(git_repo, "packages/demo/src/maple_demo/messy.py", '"""Messy."""\nVALUE=( 1 )\n')
    assert staged.main(git_repo) == 1
    err = capsys.readouterr().err.replace("\\", "/")
    assert f"{MODULE}:3:8: F401" in err
    assert "Would reformat: packages/demo/src/maple_demo/messy.py" in err


@NEEDS_GIT
def test_the_staged_copy_is_checked_not_the_working_copy(git_repo: Path):
    _stage(git_repo, MODULE, UNUSED_IMPORT)
    _write(git_repo, MODULE, CLEAN)  # fixed on disk, but not staged
    found = staged.problems(git_repo)
    assert len(found) == 1
    assert ":3:8:" in found[0]
    assert "`os` imported but unused" in found[0]

    _stage(git_repo, MODULE, CLEAN)
    _write(git_repo, MODULE, '"""Broken on disk only."""\nVALUE=( 1 )\n')
    assert staged.problems(git_repo) == []


@NEEDS_GIT
def test_a_staged_copy_that_is_not_formatted_is_found(git_repo: Path):
    _stage(git_repo, MODULE, '"""Messy."""\nVALUE=( 1 )\n')
    _write(git_repo, MODULE, CLEAN)
    assert staged.problems(git_repo) == [f"Would reformat: {MODULE} (staged copy)"]


@NEEDS_GIT
def test_legacy_code_and_other_files_are_not_checked(git_repo: Path):
    _stage(git_repo, "src/common/old.py", "import os\nx=1\n")
    _stage(git_repo, "main.py", "import os\n")
    _stage(git_repo, "packages/demo/README.md", "# demo\n")
    assert staged.problems(git_repo) == []


def test_outside_a_git_repository_the_hook_says_so(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    if shutil.which("git") is None:
        pytest.skip("needs git")
    assert staged.main(tmp_path) == 1
    assert "pre-commit:" in capsys.readouterr().err


# --- installing the hooks ---------------------------------------------------------------


def _hooks(root: Path) -> Path:
    return root / ".git/hooks"


@NEEDS_GIT
def test_install_replaces_the_lfs_pre_push_and_leaves_everything_else(git_repo: Path):
    hooks = _hooks(git_repo)
    _write(hooks, "pre-push", LFS_PRE_PUSH)
    _write(hooks, "post-commit", LFS_PRE_PUSH.replace("pre-push", "post-commit"))
    _write(hooks, "post-merge.disabled", "#!/bin/sh\ncurl localhost\n")

    done = install.install(git_repo)
    assert [line.split(":")[0] for line in done] == ["pre-commit", "commit-msg", "pre-push"]
    pre_push = (hooks / "pre-push").read_text(encoding="utf-8")
    assert install.MARKER in pre_push
    assert 'git lfs pre-push "$@"' in pre_push
    assert ".githooks/pre-push" in pre_push
    assert "git lfs post-commit" in (hooks / "post-commit").read_text(encoding="utf-8")
    assert (hooks / "post-merge.disabled").read_text(encoding="utf-8") == "#!/bin/sh\ncurl localhost\n"
    assert b"\r\n" not in (hooks / "pre-commit").read_bytes()

    assert install.install(git_repo) == done  # a second run changes nothing


@NEEDS_GIT
def test_a_foreign_hook_stops_the_install_unless_forced(git_repo: Path, capsys: pytest.CaptureFixture[str]):
    hooks = _hooks(git_repo)
    _write(hooks, "commit-msg", "#!/bin/sh\necho mine\n")
    with pytest.raises(install.HookConflictError, match="commit-msg"):
        install.install(git_repo)
    assert not (hooks / "pre-commit").exists()  # nothing was written

    done = install.install(git_repo, force=True)
    assert "commit-msg: kept the old hook as commit-msg.before-maple" in done
    assert (hooks / "commit-msg.before-maple").read_text(encoding="utf-8") == "#!/bin/sh\necho mine\n"


@NEEDS_GIT
def test_a_set_hooks_path_stops_the_install(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    _git(git_repo, "config", "core.hooksPath", ".githooks")
    with pytest.raises(ToolError, match=r"core\.hooksPath"):
        install.install(git_repo)
    monkeypatch.chdir(git_repo)
    assert install.main([]) == 1
    assert "hooks not installed" in capsys.readouterr().err


@NEEDS_GIT
def test_the_command_installs_into_the_repository_it_runs_in(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.chdir(git_repo)
    assert install.main([]) == 0
    assert "pre-push: installed" in capsys.readouterr().out


# --- the installed hooks, end to end ----------------------------------------------------


@NEEDS_GIT
def test_a_commit_runs_the_checkouts_own_hooks_and_a_branch_without_them_commits(git_repo: Path):
    install.install(git_repo)
    _write(git_repo, ".githooks/pre-commit", "#!/bin/sh\necho blocked by pre-commit >&2\nexit 1\n")
    _write(git_repo, ".githooks/commit-msg", '#!/bin/sh\ngrep -q "^feat" "$1" || { echo bad message >&2; exit 1; }\n')

    blocked = _git(git_repo, "commit", "--allow-empty", "-m", "feat: x", check=False)
    assert blocked.returncode != 0
    assert "blocked by pre-commit" in blocked.stderr

    _write(git_repo, ".githooks/pre-commit", "#!/bin/sh\nexit 0\n")
    assert _git(git_repo, "commit", "--allow-empty", "-m", "nope", check=False).returncode != 0
    assert _git(git_repo, "commit", "--allow-empty", "-m", "feat: x", check=False).returncode == 0

    for name in ("pre-commit", "commit-msg"):
        (git_repo / ".githooks" / name).unlink()  # a branch from before the hooks
    assert _git(git_repo, "commit", "--allow-empty", "-m", "anything goes", check=False).returncode == 0


@pytest.mark.skipif(shutil.which("git-lfs") is None, reason="needs git and git-lfs")
def test_a_push_runs_git_lfs_then_the_checkouts_pre_push_with_the_refs(
    git_repo: Path, tmp_path_factory: pytest.TempPathFactory
):
    remote = tmp_path_factory.mktemp("remote")
    _git(remote, "init", "-q", "--bare")
    install.install(git_repo)
    _write(git_repo, ".githooks/pre-push", '#!/bin/sh\ncat > pushed.txt\necho "$1" >> pushed.txt\nexit 0\n')

    pushed = _git(git_repo, "push", "-q", str(remote), "HEAD:refs/heads/work", check=False)
    assert pushed.returncode == 0, pushed.stderr
    record = (git_repo / "pushed.txt").read_text(encoding="utf-8")
    assert "refs/heads/work" in record

    _write(git_repo, ".githooks/pre-push", "#!/bin/sh\necho gates failed >&2\nexit 1\n")
    _git(git_repo, "commit", "-q", "--allow-empty", "-m", "chore: more", "--no-verify")
    refused = _git(git_repo, "push", "-q", str(remote), "HEAD:refs/heads/work", check=False)
    assert refused.returncode != 0
    assert "gates failed" in refused.stderr
