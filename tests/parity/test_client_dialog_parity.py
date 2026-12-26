"""Parity: the client's native error box, found by ``maple_vision.capture.client_dialog`` and by legacy.

The legacy side is ``legacy_client_dialog_reference``, frozen from ``src/login/launcher_screen.py``.
Both look at the same made desktops (a process, its windows, their classes and texts), and at this
machine's real one for a process that does not run.
"""

from __future__ import annotations

import ast
import random
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from maple_vision.capture.client_dialog import CLIENT_PROCESS, WindowsDesktop, find_client_dialog

if sys.platform != "win32":
    pytest.skip("legacy looks through the Windows API", allow_module_level=True)

from . import legacy_client_dialog_reference as legacy

ROOT = Path(__file__).resolve().parents[2]
CLASSES = ("#32770", "MapleStoryClass", "Static", "Button")
TEXTS = ("", "  ", "The connection to the server has ended.\nPlease try it again later.", " OK ", "Error")
RUNS = 500


@dataclass
class MadeDesktop:
    """``pid`` None: the client does not run."""

    pid: int | None = 4242
    windows: list[int] = field(default_factory=list)
    inside: dict[int, list[int]] = field(default_factory=dict)
    classes: dict[int, str] = field(default_factory=dict)
    texts: dict[int, str] = field(default_factory=dict)

    def process_id(self, name: str) -> int | None:
        assert name == CLIENT_PROCESS == legacy.CLIENT_PROCESS_NAME
        return self.pid

    def top_windows(self, process_id: int) -> list[int]:
        assert process_id == self.pid
        return self.windows

    def children(self, hwnd: int) -> list[int]:
        return self.inside.get(hwnd, [])

    def class_name(self, hwnd: int) -> str:
        return self.classes[hwnd]

    def text(self, hwnd: int) -> str:
        return self.texts.get(hwnd, "")


def by_legacy(desktop: MadeDesktop, monkeypatch: pytest.MonkeyPatch) -> tuple[int, str] | None:
    monkeypatch.setattr(legacy, "_class_name", desktop.class_name)
    monkeypatch.setattr(legacy, "_window_text", desktop.text)
    monkeypatch.setattr(legacy, "_child_windows", desktop.children)
    monkeypatch.setattr(legacy.LauncherScreen, "_find_process_pid", staticmethod(desktop.process_id))
    monkeypatch.setattr(legacy.LauncherScreen, "_find_top_windows", staticmethod(desktop.top_windows))
    found = legacy.LauncherScreen().find_client_error_dialog()
    return None if found is None else (found.hwnd, found.text)


def test_the_same_dialog_on_made_desktops(monkeypatch: pytest.MonkeyPatch):
    found = 0
    for seed in range(RUNS):
        rng = random.Random(seed)
        handles = list(range(1, 13))
        desktop = MadeDesktop(
            pid=rng.choice((4242, 4242, 4242, None)),
            windows=handles[: rng.randrange(4)],
            inside={hwnd: handles[4 * hwnd : 4 * hwnd + rng.randrange(5)] for hwnd in (1, 2, 3)},
            classes={hwnd: rng.choice(CLASSES) for hwnd in handles},
            texts={hwnd: rng.choice(TEXTS) for hwnd in handles},
        )
        new, old = find_client_dialog(desktop), by_legacy(desktop, monkeypatch)
        assert (None if new is None else (new.hwnd, new.text)) == old
        found += old is not None
    assert found > RUNS // 10


def test_the_real_desktop_has_no_such_process_and_the_same_windows_of_this_one():
    desktop = WindowsDesktop()
    assert desktop.process_id("no-such-program.exe") is None
    assert legacy.LauncherScreen._find_process_pid("no-such-program.exe") is None
    name = Path(sys.executable).name
    assert desktop.process_id(name) == legacy.LauncherScreen._find_process_pid(name)
    shell = desktop.process_id("explorer.exe")
    if shell is not None:
        assert set(desktop.top_windows(shell)) == set(legacy.LauncherScreen._find_top_windows(shell))


def constant(path: Path, name: str) -> object:
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{path} has no {name}")


def test_the_frozen_copy_says_what_legacy_says_today():
    def bodies(path: Path) -> dict[str, str]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        nodes = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.ClassDef))]
        return {node.name: ast.dump(node) for node in nodes if node.name != "LauncherScreen"}

    today = bodies(ROOT / "src" / "login" / "launcher_screen.py")
    frozen = bodies(Path(legacy.__file__))
    frozen.pop("callback", None)  # one name for several inner functions; their outer ones are compared
    assert len(frozen) >= 8
    for name in ("CLIENT_PROCESS_NAME", "DIALOG_CLASS", "TH32CS_SNAPPROCESS", "MAX_PATH"):
        assert constant(Path(legacy.__file__), name) == constant(ROOT / "src" / "login" / "launcher_screen.py", name)
    assert {name: today[name] for name in frozen} == frozen
