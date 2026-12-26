"""The bundle's manifest, stamp and assets, and what its builder and starters say."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from maple_agent.api.version import read_version
from maple_agent.bundle import BundleError, copy_assets, needed_assets, problems, seal
from maple_agent.bundle.__main__ import main
from maple_agent.bundle.manifest import MANIFEST, SHOWN_PROBLEMS, sha256_of
from maple_agent.folders import installation
from maple_contracts.common import BuildStamp

ROOT = installation()
ASSETS = ROOT / "assets"
NOW = datetime(2026, 12, 27, tzinfo=UTC)
STAMP = BuildStamp(version="1.37.0", commit="a5555fb1", branch="port/agent-bundle", built_at=NOW)
SCRIPTS = ROOT / "scripts" / "vm"


def bundle(folder: Path) -> Path:
    for name, text in {
        "python/python.exe": "MZ",
        "python/Lib/a.py": "A = 1\n",
        "assets/x.png": "x",
        "run.cmd": "@",
    }.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    seal(folder, STAMP)
    return folder


def test_a_sealed_bundle_is_whole_and_its_stamp_names_the_manifest(tmp_path: Path):
    root = bundle(tmp_path)
    assert problems(root) == ()
    listed = json.loads((root / MANIFEST).read_text(encoding="utf-8"))["files"]
    assert [file["path"] for file in listed] == ["assets/x.png", "python/Lib/a.py", "python/python.exe", "run.cmd"]
    version = read_version(root, NOW)
    assert (version.version, version.git_sha) == ("1.37.0", "a5555fb1")
    assert version.build is not None
    assert version.build.manifest_sha256 == sha256_of(root / MANIFEST)
    assert (version.build.built_at, version.build.dirty) == (NOW, False)


def test_a_missing_a_changed_and_an_added_file_are_each_named(tmp_path: Path):
    root = bundle(tmp_path)
    (root / "assets/x.png").unlink()
    (root / "python/Lib/a.py").write_text("A = 2\n", encoding="utf-8")
    (root / "run.cmd").write_text("@@", encoding="utf-8")
    (root / "python/Lib/json.py").write_text("", encoding="utf-8")
    (root / "Python").mkdir(exist_ok=True)  # another case is the same folder on Windows, and another one elsewhere
    (root / "Python" / "Site.py").write_text("", encoding="utf-8")
    (root / "notes.txt").write_text("somebody's own", encoding="utf-8")
    found = problems(root)
    assert {name.casefold() for name in found[3:]} == {
        "notes.txt: is not in the manifest",
        "python/lib/json.py: is not in the manifest",
        "python/site.py: is not in the manifest",
    }
    assert found[:3] == (
        "assets/x.png: is missing",
        "python/Lib/a.py: has been changed",
        "run.cmd: has 2 bytes, not 1",
    )


def test_a_manifest_that_is_not_the_stamps_is_refused(tmp_path: Path):
    root = bundle(tmp_path)
    text = (root / MANIFEST).read_text(encoding="utf-8")
    (root / MANIFEST).write_text(text.replace("run.cmd", "run.bat"), encoding="utf-8")
    assert problems(root) == (f"{MANIFEST} is not the one the build stamp names",)
    (root / MANIFEST).write_text("{}", encoding="utf-8")
    assert "cannot be read" in problems(root)[0]
    (root / MANIFEST).unlink()
    assert "is no bundle" in problems(root)[0]


def rename_in_manifest(root: Path, old: str, new: str) -> None:
    """Have the manifest name another file, and the stamp that manifest."""
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    [entry] = [file for file in manifest["files"] if file["path"] == old]
    entry["path"] = new
    (root / MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
    stamp = json.loads((root / "build_stamp.json").read_text(encoding="utf-8"))
    stamp["manifest_sha256"] = sha256_of(root / MANIFEST)
    (root / "build_stamp.json").write_text(json.dumps(stamp), encoding="utf-8")


@pytest.mark.parametrize(
    "name",
    ["../x.png", "assets/../../x.png", "..\\x.png", "assets\\x.png", "C:/x.png", "C:\\x.png", "C:x.png", "/x.png", "."],
)
def test_a_manifest_cannot_name_a_file_outside_the_bundle(tmp_path: Path, name: str):
    root = bundle(tmp_path / "bundle")
    (tmp_path / "x.png").write_text("x", encoding="utf-8")  # with the size and the hash it asks for
    rename_in_manifest(root, "assets/x.png", name)
    assert f"{name!r}: leads outside the bundle" in problems(root)


def link(at: Path, to: Path) -> None:
    """A link to a folder: a junction on Windows, which needs no rights."""
    if sys.platform == "win32":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(at), str(to)], check=True, capture_output=True, timeout=30)
    else:
        at.symlink_to(to, target_is_directory=True)


def test_a_folder_that_is_a_link_is_not_followed(tmp_path: Path):
    root = bundle(tmp_path / "bundle")
    (root / "assets").rename(tmp_path / "elsewhere")
    link(root / "assets", tmp_path / "elsewhere")
    assert (root / "assets" / "x.png").is_file()  # the very file, by way of the link
    found = problems(root)
    assert "'assets/x.png': leads outside the bundle" in found
    assert "assets: is not in the manifest" in found


def test_a_part_of_the_bundle_can_be_looked_at_again(tmp_path: Path):
    root = bundle(tmp_path)
    (root / "assets/x.png").write_text("y", encoding="utf-8")
    assert problems(root, ("python/",)) == ()
    (root / "python/Lib/a.py").write_text("A = 3\n", encoding="utf-8")
    assert problems(root, ("python/",)) == ("python/Lib/a.py: has been changed",)


def test_many_problems_are_cut_short_and_nothing_to_seal_is_an_error(tmp_path: Path):
    root = bundle(tmp_path / "many")
    for number in range(SHOWN_PROBLEMS + 5):
        (root / "assets" / f"{number}.png").write_text("", encoding="utf-8")
    found = problems(root)
    assert (len(found), found[-1]) == (SHOWN_PROBLEMS + 1, "and 5 more")
    (tmp_path / "empty").mkdir()
    with pytest.raises(BundleError, match="nothing"):
        seal(tmp_path / "empty", STAMP)


def test_the_assets_are_the_ones_the_watchers_and_the_capture_read(tmp_path: Path):
    names = copy_assets(ASSETS, tmp_path / "assets")
    assert names[:2] == ("manifest.json", "models.toml")
    assert len(names) == 14  # the two manifests, eleven pictures and one model
    assert "game/detection.minimap.player.png" in names
    assert not any(name.endswith(".onnx") for name in names)  # the rune model of 244 MB among them
    assert needed_assets(tmp_path / "assets") == names  # they pass their manifests' checks where they are now
    for changed in ("detection/minimap/rune.png", "detection/lie_detector/starburst_text_weights.npy"):
        kept = (tmp_path / "assets" / changed).read_bytes()
        (tmp_path / "assets" / changed).write_bytes(b"other")
        with pytest.raises(BundleError):
            needed_assets(tmp_path / "assets")
        (tmp_path / "assets" / changed).write_bytes(kept)


def test_the_command_line_copies_seals_and_checks(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    where = ["--bundle", str(tmp_path)]
    assert main(["check", *where]) == 1
    assert "is no bundle" in capsys.readouterr().err
    assert main(["assets", "--source", str(ASSETS), *where]) == 0
    project = tmp_path.parent / "pyproject.toml"
    project.write_text('[tool.x]\nversion = "9"\n[project]\nname = "n"\nversion = "1.37.0"\n', encoding="utf-8")
    lock = "0f" * 32
    words = ["--project", str(project), "--commit", "a5555fb1", "--branch", "b", "--dirty", "--lock-sha256", lock]
    assert main(["seal", *where, *words], NOW) == 0
    assert main(["check", *where]) == 0
    assert "14 asset files" in capsys.readouterr().out
    build = read_version(tmp_path, NOW).build
    assert build is not None
    assert (build.version, build.dirty, build.built_at, build.lock_sha256) == ("1.37.0", True, NOW, lock)
    project.write_text("[tool.x]\nversion = '9'\n", encoding="utf-8")
    assert main(["seal", *where, *words], NOW) == 1
    assert "names no version" in capsys.readouterr().err


# --- the scripts, which only the build itself runs ---------------------------------------------


def test_the_builder_takes_every_package_the_agent_is_made_of_and_no_offline_tool():
    text = (SCRIPTS / "Build-AgentBundle.ps1").read_text(encoding="ascii")
    line = next(line for line in text.splitlines() if line.strip().startswith("[string[]]$Package"))
    named = set(re.findall(r"'(maple-\w+)'", line))
    project = (ROOT / "packages" / "agent" / "pyproject.toml").read_text(encoding="utf-8")
    wanted = set(re.findall(r'^    "(maple-\w+)"', project, flags=re.MULTILINE)) | {"maple-agent"}
    assert named == wanted


@pytest.mark.parametrize(("name", "minutes"), [("run-watch-check.cmd", "60"), ("run-watch-check-smoke.cmd", "5")])
def test_a_starter_uses_the_bundles_python_and_says_when_the_window_may_be_closed(name: str, minutes: str):
    lines = (SCRIPTS / "agent-bundle" / name).read_text(encoding="ascii").splitlines()
    command = f'"%~dp0python\\python.exe" -I -B -m maple_agent.watch_check --minutes {minutes} %*'
    assert command in lines
    assert ".venv" not in "".join(lines)
    assert any("Leave this window open" in line for line in lines if line.startswith("echo"))
    after = lines[lines.index(command) + 1 :]
    assert after[0] == "set RESULT=%ERRORLEVEL%"  # before anything else can change it
    assert after[-3:] == ["echo Done. You can close this window.", "pause", "exit /b %RESULT%"]


@pytest.mark.skipif(sys.platform != "win32", reason="a command file is Windows'")
@pytest.mark.parametrize(
    ("code", "said"),
    [(0, "nothing failed"), (3, "something FAILED"), (1, "CUT SHORT"), (9009, "did NOT RUN (code 9009)")],
)
def test_a_starter_says_how_it_ended_and_returns_the_code(tmp_path: Path, code: int, said: str):
    lines = (SCRIPTS / "agent-bundle" / "run-watch-check.cmd").read_text(encoding="ascii").splitlines()
    made = [f"cmd /c exit {code}" if line.startswith('"%~dp0python') else line for line in lines]
    starter = tmp_path / "run.cmd"
    starter.write_text("\r\n".join(made) + "\r\n", encoding="ascii", newline="")
    ended = subprocess.run(["cmd", "/c", str(starter)], stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    assert ended.returncode == code
    results = [line for line in ended.stdout.decode().splitlines() if line.startswith("The check")]
    assert len(results) == 1
    assert said in results[0]
