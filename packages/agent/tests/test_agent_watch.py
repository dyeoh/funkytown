"""The watchers a look at a time: seen, still seen, gone, seen again; what the bot thread makes of it."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from agent_rig import NOW, LoopRig, bgra, screen
from maple_agent.folders import installation
from maple_agent.runtime import IntentLanes, Lane
from maple_agent.settings import AgentSettings, WatchersSection
from maple_agent.sources import watcher_metrics
from maple_agent.watch import Kit, SightingAnswers, View, Watchers, What, watcher_plans
from maple_agent.watch import looks as looks_module
from maple_agent.watch.eye import Eye
from maple_agent.watch.sights import Ended, Presence, Sight, client_box
from maple_contracts.api.v1 import Alert, AlertSeverity, BotState, LieDetectorDetected, RuneDetected, StateChanged
from maple_contracts.common import ClientBox
from maple_core.bus import EventBus
from maple_core.timing import FakeClock
from structlog.testing import capture_logs
from watch_scenes import (
    PANEL_AT,
    RUNE_AT,
    asset,
    fixture,
    jail,
    put,
    view,
    with_dialog,
    with_message,
    with_panel,
    with_rune,
    with_title,
)

ASSETS = installation() / "assets"
PLANS = {plan.name: plan for plan in watcher_plans()}


class MadeDesktop:
    """A desktop on which the client shows an error box, or does not."""

    def __init__(self) -> None:
        self.text_shown: str | None = None

    def process_id(self, name: str) -> int | None:
        return 4242

    def top_windows(self, process_id: int) -> list[int]:
        return [100] if self.text_shown is None else [100, 200]

    def children(self, hwnd: int) -> list[int]:
        return [201]

    def class_name(self, hwnd: int) -> str:
        return {100: "MapleStoryClass", 200: "#32770", 201: "Static"}[hwnd]

    def text(self, hwnd: int) -> str:
        return self.text_shown or ""


class Watching:
    """One watcher that looks at one frame after the other, each at its next turn."""

    def __init__(self, name: str) -> None:
        self.clock, self.desktop, self.seq = FakeClock(100.0), MadeDesktop(), 0
        self.eye = Eye(PLANS[name], self.clock)
        self.eye.open(Kit(ASSETS, self.clock, lambda: self.desktop))
        assert self.eye.facts.on
        self.ended: list[Ended] = []

    def see(self, image: Any, times: int = 1, **more: Any) -> int | None:
        """The number of the sighting there is after ``times`` looks at ``image``."""
        for _ in range(times):
            self.seq += 1
            self.clock.advance(self.eye.plan.every_s)
            shown = view(image, self.seq, self.clock.now(), NOW, **more)
            assert self.eye.is_due(shown)
            self.eye.look(shown, self.ended.append)
        return None if self.eye.current is None else self.eye.current.number

    @property
    def sight(self) -> Sight:
        assert self.eye.current is not None
        return self.eye.current.sight


def with_two_rows(name: str) -> Any:
    return fixture(f"lie_detector/{name}")


SCENES: dict[str, tuple[Callable[[], Any], What, int]] = {
    "rune": (with_rune, What.RUNE, 1),
    "text_panel": (with_panel, What.CAPTCHA, 2),
    "entry_notice": (lambda: with_two_rows("starburst_green.jpg"), What.CLICKER, 2),
    "death": (lambda: with_dialog("ui.dialog.revive"), What.DEATH, 1),
    "max_meso": (with_message, What.MAX_MESO, 3),
    "room_of_truth": (jail, What.ROOM_OF_TRUTH, 3),
}


@pytest.mark.parametrize("name", list(SCENES))
def test_what_is_there_is_seen_once_until_it_is_gone_and_then_anew(name: str):
    scene, what, looks = SCENES[name]
    watching, shown, plain = Watching(name), scene(), screen()
    assert watching.see(plain, 3) is None
    assert watching.see(shown, looks) == 1
    assert (watching.sight.what, watching.sight.box is None) == (what, False)
    assert watching.eye.current is not None
    assert watching.eye.current.frame_seq == 3 + looks or name == "entry_notice"  # which may be sure at once
    assert watching.see(shown, 5) == 1  # the same on every later frame
    assert watching.see(plain) == 1  # one miss is no end
    gone = int(PLANS[name].gone_s / PLANS[name].every_s) + 2
    assert watching.see(plain, gone if name != "room_of_truth" else 125) is None
    assert [(ended.sighting.number, ended.sighting.sight.what) for ended in watching.ended] == [(1, what)]
    assert watching.see(shown, looks) == 2


@pytest.mark.parametrize("family", ["figure", "violetta"])
def test_a_minigame_is_seen_with_its_window(family: str):
    watching = Watching("minigames")
    assert watching.see(with_title(family)) == 1  # so sure that one look is enough
    window = {"figure": (492, 91, 1260, 690), "violetta": (318, 95, 759, 413)}[family]
    assert watching.sight.box == ClientBox(x1=window[0], y1=window[1], x2=window[2], y2=window[3])
    other = {"figure": "violetta", "violetta": "figure"}[family]
    watching.see(screen())
    assert watching.see(with_title(other)) == 2  # another window is another sighting, at once
    assert watching.sight.what.value == other
    assert [ended.sighting.sight.what.value for ended in watching.ended] == [family]


def test_the_places_are_in_client_pixels():
    rune, panel = Watching("rune"), Watching("text_panel")
    rune.see(with_rune())
    assert rune.sight.centre is not None
    assert abs(rune.sight.centre.x - (9 + RUNE_AT[0] + 5)) <= 1
    assert abs(rune.sight.centre.y - (70 + RUNE_AT[1] + 5)) <= 1
    panel.see(with_panel(), 2)
    assert panel.sight.box is not None
    assert abs(panel.sight.box.x1 - PANEL_AT[0]) <= 2
    assert abs(panel.sight.box.y1 - PANEL_AT[1]) <= 2
    assert (panel.sight.box.width, panel.sight.box.height) == (240, 220)
    assert client_box(-10, -10, 5, 5) is None


def test_the_game_menu_is_not_the_entry_notice():
    watching = Watching("entry_notice")
    menu = with_two_rows("starburst_neg_game_menu.jpg")
    assert watching.eye._look._detector.update(menu) or watching.eye._look._detector.update(menu)  # type: ignore[union-attr]
    assert watching.see(menu, 6) is None


def test_the_entry_notice_says_what_its_text_check_makes_of_it():
    watching = Watching("entry_notice")
    watching.see(with_two_rows("starburst_green.jpg"), 2)
    assert watching.sight.text_score is not None
    assert watching.sight.text_score > 0


def test_no_rune_is_looked_for_without_a_minimap():
    watching = Watching("rune")
    blind = View(1, with_rune(), None, None, has_player=False, now=200.0, at=NOW)
    watching.eye.look(blind, watching.ended.append)
    assert watching.eye.current is None


def test_a_lost_game_is_the_clients_error_box_or_a_screen_without_a_player():
    watching = Watching("lost_game")
    dialog = with_dialog("ui.login.disconnected_dialog", (490, 330))
    assert watching.see(dialog, 5) is None  # a player on the minimap: the pictures are not even looked for
    assert watching.see(dialog, has_player=False) is None
    assert watching.see(dialog, has_player=False) == 1
    assert watching.sight.what is What.DISCONNECTED
    assert watching.see(with_dialog("ui.login.login_button", (540, 460)), 2, has_player=False) == 2
    assert watching.sight.what is What.LOGIN_SCREEN
    watching.desktop.text_shown = "The connection to the server has ended."
    nothing = View(0, screen()[:0, :0], None, None, has_player=False, now=1000.0, at=NOW)
    assert watching.eye.is_due(nothing)  # it needs no frame
    watching.eye.look(nothing, watching.ended.append)
    assert (watching.sight.what, watching.sight.text) == (What.CLIENT_ERROR, "The connection to the server has ended.")
    assert watching.eye.current is not None
    assert watching.eye.current.frame_seq is None


def test_a_watcher_looks_at_its_pace_and_at_each_frame_once():
    eye = Watching("rune").eye
    plain = screen()
    first = view(plain, 1, 100.0, NOW)
    assert eye.is_due(first)
    eye.look(first, lambda _ended: None)
    assert not eye.is_due(view(plain, 2, 100.2, NOW))
    assert not eye.is_due(view(plain, 1, 100.3, NOW))  # the same frame
    assert not eye.is_due(view(plain, 0, 100.3, NOW))  # none
    assert eye.is_due(view(plain, 9, 100.3, NOW))  # those between are not looked at


def test_a_look_that_fails_ends_nothing_and_is_logged_once_a_minute(monkeypatch: pytest.MonkeyPatch):
    watching = Watching("rune")

    def fail(_view: View) -> None:
        raise RuntimeError("no")

    monkeypatch.setattr(watching.eye._look, "look", fail)
    with capture_logs() as logs:
        watching.see(screen(), 10)
    assert [line["event"] for line in logs] == ["watch.look_failed"]
    assert watching.eye.facts.on
    assert watching.eye.facts.looked_at is not None


def test_a_presence_that_flickers_is_one_and_another_thing_is_another():
    presence = Presence("lost_game", 5.0)
    login, box = Sight(What.LOGIN_SCREEN, 0.9), Sight(What.CLIENT_ERROR)
    for now in (0.0, 4.9, 9.8):
        assert presence.seen(login, 1, now, NOW) is None
        assert presence.missed(now + 4.8) is None
    ended = presence.seen(box, 9, 12.0, NOW)
    assert ended is not None
    assert (ended.sighting.number, ended.lasted_s, ended.look_count) == (1, 9.8, 3)
    assert presence.current is not None
    assert (presence.current.number, presence.current.sight) == (2, box)


# --- what cannot be loaded ---------------------------------------------------------------------


def some_assets(folder: Path, *without: str) -> Path:
    """A copy of the pictures and models the watchers use, less some files."""
    names = [
        "manifest.json",
        "models.toml",
        "detection/lie_detector/starburst_text_edges.png",
        "detection/lie_detector/starburst_text_weights.npy",
        "detection/lie_detector/title_figure.png",
        "detection/lie_detector/title_violetta.png",
        "detection/lie_detector/room_of_truth_label.png",
        "detection/minimap/rune.png",
        "ui/dialog/revive.png",
        "ui/menu/character_header.png",
        "ui/login/disconnected_dialog.png",
        "ui/login/login_button.png",
        "ui/storage/max_meso.png",
    ]
    for name in names:
        if name not in without:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ASSETS / name, folder / name)
    return folder


def watchers_of(assets: Path, clock: FakeClock) -> Watchers:
    """Watchers that are loaded and turned by hand."""
    answers = SightingAnswers(PLANS, EventBus())
    kit = Kit(assets, clock, lambda: None)
    made = Watchers(watcher_plans(), kit, None, IntentLanes(), answers.answered, clock)  # type: ignore[arg-type]
    made.load()
    return made


def test_a_missing_picture_and_a_changed_model_turn_off_their_own_watchers_only(tmp_path: Path):
    assets = some_assets(tmp_path, "detection/minimap/rune.png")
    (assets / "detection/lie_detector/starburst_text_weights.npy").write_bytes(b"something else")
    with capture_logs() as logs:
        watchers = watchers_of(assets, FakeClock(1.0))
        for seq in range(1, 4):
            watchers.run_pass(view(with_rune(), seq, float(seq), NOW))
    assert watchers.off == ("entry_notice", "rune")
    lines = {line["watcher"]: line["reason"] for line in logs if line["event"] == "watch.watcher_off"}
    assert set(lines) == {"entry_notice", "rune"}
    assert sum(line["event"] == "watch.watcher_off" for line in logs) == 2  # once each
    assert "missing" in lines["rune"]
    assert "starburst_text_weights.npy" in lines["entry_notice"]
    [started] = [line for line in logs if line["event"] == "watch.started"]
    assert started["off"] == ["entry_notice", "rune"]
    assert watchers.idle_s() is not None  # the others look
    on = {metric.labels: metric.value for metric in watcher_metrics(watchers) if metric.name == "maple_watcher_on"}
    assert on[("watcher", "rune"),] == 0
    assert on[("watcher", "death"),] == 1


def test_without_any_manifest_every_watcher_with_pictures_is_off_and_nothing_raises(tmp_path: Path):
    watchers = watchers_of(tmp_path, FakeClock(1.0))
    assert set(watchers.off) == set(PLANS) - {"text_panel"}  # which finds its panel by its layout


def test_a_loader_nobody_expected_to_fail_costs_its_watcher_only(monkeypatch: pytest.MonkeyPatch):
    def broken(_symbol: object) -> None:
        raise ZeroDivisionError

    monkeypatch.setattr(looks_module, "RuneFinder", broken)
    with capture_logs() as logs:
        assert watchers_of(ASSETS, FakeClock(1.0)).off == ("rune",)
    assert "watch.watcher_failed_to_load" in [line["event"] for line in logs]


# --- on the bot thread -------------------------------------------------------------------------


class WatchedLoop:
    """The bot loop and the watchers, both turned by hand on one clock."""

    def __init__(self, state: BotState = BotState.CLIENT_CLOSED) -> None:
        self.rig = LoopRig(state=state)
        self.rig.open_window()
        self.rig.watchers.load()

    def frame(self, image: Any, seconds: float = 0.5) -> None:
        """One frame, and a pass over it."""
        self.rig.clock.advance(seconds)
        assert self.rig.source is not None
        self.rig.source.emit(bgra(image), self.rig.clock.now())
        self.rig.vision.capture.step()
        self.rig.watchers.run_pass(self.rig.watchers._views.newest())

    def turns(self, count: int = 4) -> None:
        for _ in range(count):
            self.rig.loop.turn()


def test_a_rune_and_a_panel_become_one_event_and_one_line_each_and_no_key():
    loop = WatchedLoop()
    with capture_logs() as logs:
        for _ in range(2):
            loop.frame(screen())
            loop.turns()
        first = loop.rig.vision.frames.latest()
        assert first is not None
        for _ in range(6):
            loop.frame(with_panel(with_rune()))
            loop.turns()
    events = loop.rig.events.drain()
    [rune] = [event for event in events if isinstance(event, RuneDetected)]
    [panel] = [event for event in events if isinstance(event, LieDetectorDetected)]
    assert (rune.frame_seq, panel.frame_seq) == (first.seq + 1, first.seq + 2)  # the panel takes two looks
    assert (rune.ts, panel.variant) == (NOW, "captcha")
    assert abs(rune.position.x - 194) + abs(rune.position.y - 105) <= 1
    assert panel.window is not None
    assert rune.score is not None
    assert rune.score >= 0.9
    assert loop.rig.sent.sent() == []
    seen = {line["watcher"]: line for line in logs if line["event"] == "watch.seen"}
    assert set(seen) == {"rune", "text_panel"}
    assert sum(line["event"] == "watch.seen" for line in logs) == 2
    assert (seen["text_panel"]["frame_seq"], seen["text_panel"]["score"]) == (panel.frame_seq, panel.score)
    assert seen["text_panel"]["left_px"] == panel.window.x1
    assert seen["rune"]["seen_at"] == "2026-12-25T00:00:00.000+00:00"


def test_seeing_changes_no_state():
    loop = WatchedLoop()
    loop.frame(screen())
    loop.turns()
    assert loop.rig.fsm.state is BotState.IDLE
    loop.rig.events.drain()
    for _ in range(3):
        loop.frame(with_dialog("ui.dialog.revive"))
        loop.turns()
    told = loop.rig.events.drain()
    assert loop.rig.fsm.state is BotState.IDLE
    assert [event for event in told if isinstance(event, StateChanged)] == []
    [alert] = [event for event in told if isinstance(event, Alert)]
    assert (alert.code, alert.severity) == ("death", AlertSeverity.WARNING)


def test_a_sighting_nobody_has_answered_is_handed_in_again_and_an_answered_one_is_not():
    loop = WatchedLoop()
    loop.frame(with_rune())
    loop.rig.lanes.flush()  # as a pause does
    assert loop.rig.lanes.take(Lane.GAMEPLAY) is None
    loop.frame(with_rune())
    loop.turns()
    assert len([event for event in loop.rig.events.drain() if isinstance(event, RuneDetected)]) == 1
    loop.frame(with_rune())
    assert loop.rig.lanes.take(Lane.GAMEPLAY) is None


def test_while_paused_a_rune_waits_and_a_dead_character_is_told():
    loop = WatchedLoop()
    loop.frame(screen())
    loop.turns()
    assert loop.rig.keeper.pause()
    dead_beside_a_rune = put(with_rune(), asset("ui.dialog.revive")[..., :3], (600, 330))
    for _ in range(2):
        loop.frame(dead_beside_a_rune)
        loop.turns()
    told = [event.type for event in loop.rig.events.drain() if isinstance(event, (Alert, RuneDetected))]
    assert told == ["alert"]
    loop.rig.keeper.resume(loop.rig.world.look())
    loop.frame(dead_beside_a_rune)
    loop.turns()
    told = [event.type for event in loop.rig.events.drain() if isinstance(event, (Alert, RuneDetected))]
    assert told == ["rune_detected"]


def test_what_is_urgent_is_critical_and_the_rest_is_served_while_the_agent_does_not_farm():
    lanes = {plan.name: plan.lane for plan in watcher_plans()}
    assert {name for name, lane in lanes.items() if lane is Lane.RECOVERY} == {"rune", "max_meso"}
    assert Lane.GAMEPLAY not in lanes.values()


def test_every_kind_of_sight_has_an_event():
    from maple_agent.watch.answers import event_of
    from maple_agent.watch.sights import Sighting

    box = ClientBox(x1=1, y1=2, x2=3, y2=4)
    for what in What:
        event = event_of(Sighting("any", 1, Sight(what, 0.91234, box), 7, NOW))
        assert (event.frame_seq, event.score, event.ts) == (7, 0.912, NOW)


def test_the_status_says_when_the_watchers_last_looked_and_which_cannot():
    loop = WatchedLoop()
    loop.rig.loop.turn()
    snapshot = loop.rig.surface.snapshot()
    assert snapshot is not None
    assert (snapshot.watchers_idle_s, snapshot.watchers_off) == (None, ())
    loop.frame(screen())
    loop.rig.clock.advance(3.0)
    loop.rig.loop.turn()
    snapshot = loop.rig.surface.snapshot()
    assert snapshot is not None
    assert snapshot.watchers_idle_s == 3.0
    eye = loop.rig.watchers._eyes[0]
    eye.open(Kit(Path("nowhere")))
    loop.rig.loop.turn()
    snapshot = loop.rig.surface.snapshot()
    assert snapshot is not None
    assert snapshot.watchers_off == (eye.plan.name,)


# --- the switches ------------------------------------------------------------------------------


def test_every_watcher_has_a_switch_and_each_is_on():
    assert set(WatchersSection.model_fields) == set(PLANS)
    assert all(AgentSettings().watchers.looks(name) for name in PLANS)
    assert not WatchersSection(rune=False).looks("rune")
