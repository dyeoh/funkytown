"""The watchers a look at a time: seen, still seen, gone, seen again; what the bot thread makes of it."""

from __future__ import annotations

import dataclasses
import math
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from agent_rig import NOW, LoopRig, bgra, screen
from maple_agent.folders import installation
from maple_agent.runtime import Intent, IntentLanes, Lane
from maple_agent.settings import AgentSettings, WatchersSection
from maple_agent.sources import watcher_metrics
from maple_agent.watch import Kit, Sighting, SightingAnswers, Sightings, View, Watchers, What, watcher_plans
from maple_agent.watch import answers as answers_module
from maple_agent.watch import looks as looks_module
from maple_agent.watch.answers import event_of
from maple_agent.watch.eye import KEPT_SIGHTINGS, Eye
from maple_agent.watch.sights import Ended, Presence, Sight, client_box
from maple_contracts.api.v1 import Alert, AlertSeverity, BotState, LieDetectorDetected, RuneDetected, StateChanged
from maple_contracts.common import ClientBox
from maple_core.bus import EventBus
from maple_core.errors import AbortedError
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
EMPTY = screen()[:0, :0]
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


NOTICE_LOOKS = 1  # this recorded notice is so sure that one look is enough
SCENES: dict[str, tuple[Callable[[], Any], What, int]] = {
    "rune": (with_rune, What.RUNE, 1),
    "text_panel": (with_panel, What.CAPTCHA, 2),
    "entry_notice": (lambda: with_two_rows("starburst_green.jpg"), What.CLICKER, NOTICE_LOOKS),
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
    assert watching.eye.current.frame_seq == 3 + looks
    assert watching.see(shown, 5) == 1  # the same on every later frame
    gone = int(PLANS[name].gone_s / PLANS[name].every_s)
    short = gone - 10 if name == "max_meso" else gone - looks - 1  # until it is sure again
    assert watching.see(plain, short) == 1  # missing for less than ``gone_s``: still there
    assert watching.see(shown, looks) == 1
    assert watching.ended == []
    assert watching.see(plain, gone + 10) is None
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


def test_a_box_is_as_large_wherever_it_lies():
    for left in (0.4, 0.5, 1.5, 2.49, 7.5):
        box = client_box(left, left, 11, 7)
        assert box is not None
        assert (box.width, box.height) == (11, 7)
    assert client_box(-3, 5, 11, 7) == ClientBox(x1=0, y1=5, x2=8, y2=12)  # cut off, not moved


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
    blind = View(1, 1, with_rune(), None, None, has_player=False, now=200.0, at=NOW)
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
    nothing = View(0, 0, screen()[:0, :0], None, None, has_player=False, now=1000.0, at=NOW)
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
        watching.see(screen(), 2)
    assert [line["event"] for line in logs] == ["watch.look_failed"]
    assert watching.eye.facts.on
    assert watching.eye.facts.looked_at is not None


def moment(seq: int, now: float) -> View:
    return View(seq, 1, EMPTY, None, None, has_player=False, now=now, at=NOW)


def test_a_presence_that_flickers_is_one_and_another_thing_is_another():
    presence = Presence("lost_game", 5.0)
    login, box = Sight(What.LOGIN_SCREEN, 0.9), Sight(What.CLIENT_ERROR)
    for now in (0.0, 4.9, 9.8):
        assert presence.seen(login, moment(1, now)) is None
        assert presence.missed(now + 4.8) is None
    ended = presence.seen(box, moment(9, 14.7))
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


def test_a_missing_picture_turns_its_own_watcher_off_and_a_changed_model_none(tmp_path: Path):
    assets = some_assets(tmp_path, "detection/minimap/rune.png")
    (assets / "detection/lie_detector/starburst_text_weights.npy").write_bytes(b"something else")
    with capture_logs() as logs:
        watchers = watchers_of(assets, FakeClock(1.0))
        shown = view(with_rune(), 1, 1.0, NOW)
        while watchers.run_pass(shown):
            pass
    assert watchers.off == ("rune",)
    lines = {line["watcher"]: line["reason"] for line in logs if line["event"] == "watch.watcher_off"}
    assert set(lines) == {"rune"}
    assert sum(line["event"] == "watch.watcher_off" for line in logs) == 1
    assert "missing" in lines["rune"]
    assert watchers.models_missing == ("entry_notice_text",)
    [missing] = [line for line in logs if line["event"] == "watch.model_missing"]
    assert (missing["model"], missing["log_level"]) == ("entry_notice_text", "error")
    assert "starburst_text_weights.npy" in missing["reason"]
    [started] = [line for line in logs if line["event"] == "watch.started"]
    assert started["off"] == ["rune"]
    assert watchers.idle_s() is not None  # the others look
    on = {metric.labels: metric.value for metric in watcher_metrics(watchers) if metric.name == "maple_watcher_on"}
    assert on[("watcher", "rune"),] == 0
    assert on[("watcher", "death"),] == 1


@pytest.mark.parametrize("damage", ["gone", "changed"])
def test_the_entry_notice_is_seen_without_its_text_model(tmp_path: Path, damage: str):
    weights = "detection/lie_detector/starburst_text_weights.npy"
    assets = some_assets(tmp_path, *([weights] if damage == "gone" else []))
    if damage == "changed":
        (assets / weights).write_bytes(b"something else")
    kit = Kit(assets, FakeClock(1.0), lambda: None)
    look = PLANS["entry_notice"].load(kit)
    picture = fixture("lie_detector/starburst_round.jpg")
    sight = next((seen for seq in range(1, 6) if (seen := look.look(view(picture, seq, seq * 0.3, NOW)))), None)
    assert sight is not None
    assert (sight.what, sight.text_score) == (What.CLICKER, None)
    assert kit.models_missing == ("entry_notice_text",)
    with_it = PLANS["entry_notice"].load(Kit(ASSETS, FakeClock(1.0), lambda: None))
    sight = next((seen for seq in range(1, 6) if (seen := with_it.look(view(picture, seq, seq * 0.3, NOW)))), None)
    assert sight is not None
    assert sight.text_score is not None


def test_the_time_between_two_looks_is_measured_from_beginning_to_beginning():
    loop = WatchedLoop()
    for _ in range(60):
        loop.rig.clock.advance(0.2)
        loop.rig.show()
        loop.rig.watchers.run_pass(loop.rig.vision.views.newest())
    gaps = {facts.name: facts.gaps for facts in loop.rig.watchers.facts}
    assert (gaps["death"].p50_ms, gaps["death"].longest_ms) == (200.0, 200.0)
    told = {(metric.name, metric.labels[0][1]) for metric in watcher_metrics(loop.rig.watchers) if metric.labels}
    assert {("maple_watcher_gap_p95_ms", "death"), ("maple_watcher_gap_p50_ms", "rune")} <= told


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
        """One frame, and passes over it until every watcher that was due has looked."""
        self.rig.clock.advance(seconds)
        assert self.rig.source is not None
        self.rig.source.emit(bgra(image), self.rig.clock.now())
        self.rig.vision.capture.step()
        self.passes()

    def passes(self) -> None:
        for _ in range(len(PLANS)):
            if not self.rig.watchers.run_pass(self.rig.vision.views.newest()):
                return
        raise AssertionError("the passes do not end")

    def turns(self, count: int = 4) -> None:
        for _ in range(count):
            self.rig.loop.turn()

    def told(self, kind: Any) -> list[Any]:
        return self.rig.told(kind)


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
    waiting = loop.rig.lanes._queues[Lane.RECOVERY]
    loop.frame(with_rune())
    assert list(waiting) == ["rune"]
    loop.rig.lanes.flush()  # as a pause does
    assert list(waiting) == []
    loop.frame(with_rune())
    assert list(waiting) == ["rune"]
    loop.turns()
    assert len(loop.told(RuneDetected)) == 1
    for _ in range(3):
        loop.frame(with_rune())
        assert list(waiting) == []
    loop.turns()
    assert loop.told(RuneDetected) == []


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
    for box in (ClientBox(x1=1, y1=2, x2=3, y2=4), None):
        for what in What:
            event = event_of(Sighting("any", 1, Sight(what, 0.91234, box), 7, NOW))
            assert (event.frame_seq, event.score, event.ts) == (7, 0.912, NOW)
            assert isinstance(event, RuneDetected) == (what is What.RUNE and box is not None)


@pytest.mark.parametrize("score", [math.nan, math.inf, -0.1])
def test_a_score_that_is_none_is_left_out_and_the_sighting_is_told_all_the_same(score: float):
    rig = LoopRig()
    sighting = Sighting("death", 1, Sight(What.DEATH, score), 7, NOW)
    with capture_logs() as logs:
        rig.lanes.submit(Intent("death", Lane.CRITICAL, Sightings("death", (sighting,))))
        rig.loop.turn()
    [alert] = rig.told(Alert)
    assert (alert.code, alert.score, rig.answers.answered("death")) == ("death", None, 1)
    assert [line["event"] for line in logs if line["event"].startswith("watch.")] == [
        "watch.score_invalid",
        "watch.seen",
    ]


def test_a_log_line_that_fails_sends_no_event_twice(monkeypatch: pytest.MonkeyPatch):
    rig = LoopRig()
    intent = Intent("death", Lane.CRITICAL, Sightings("death", (Sighting("death", 1, Sight(What.DEATH), 7, NOW),)))

    def fail(*_args: object, **_fields: object) -> None:
        raise OSError("no log")

    monkeypatch.setattr(answers_module.log, "info", fail, raising=False)
    for _ in range(2):
        rig.lanes.submit(intent)
        rig.loop.guarded_turn()
    assert len(rig.told(Alert)) == 1


# --- nothing is lost between the watcher and the bot thread ------------------------------------


def test_what_ends_or_is_followed_by_another_before_it_is_answered_is_told_in_order():
    loop = WatchedLoop()
    loop.frame(with_title("figure"), 1.0)
    loop.frame(with_title("violetta"), 1.0)  # the same watcher sees another thing
    for _ in range(20):
        loop.frame(screen(), 1.0)  # and that is gone as well: the bot thread was in a long step
    loop.rig.clock.advance(5.0)
    with capture_logs() as logs:
        loop.turns()
    told = loop.told(LieDetectorDetected)
    assert [event.variant for event in told] == ["figure", "violetta"]
    seen = [line for line in logs if line["event"] == "watch.seen"]
    assert [line["number"] for line in seen] == [1, 2]
    assert seen[0]["answered_ms"] == 26_000
    loop.frame(screen(), 1.0)
    loop.turns()
    assert loop.told(LieDetectorDetected) == []


def test_the_sightings_that_wait_are_bounded_and_the_loss_is_said():
    watching = Watching("minigames")
    with capture_logs() as logs:
        for number in range(KEPT_SIGHTINGS + 3):
            watching.see(with_title("violetta" if number % 2 else "figure"))
    waiting = watching.eye.unanswered(0)
    assert waiting is not None
    assert [sighting.number for sighting in waiting.items] == list(range(4, KEPT_SIGHTINGS + 4))
    assert [line["last_number"] for line in logs if line["event"] == "watch.sightings_dropped"] == [1]
    assert watching.eye.unanswered(KEPT_SIGHTINGS + 3) is None


# --- no frames, another game -------------------------------------------------------------------


def test_a_sighting_ends_when_there_is_nothing_to_look_at_and_what_comes_later_is_new():
    loop = WatchedLoop()
    loop.frame(with_dialog("ui.dialog.revive"))
    loop.turns()
    assert len(loop.told(Alert)) == 1
    with capture_logs() as logs:
        for _ in range(12):  # the capture stands still: the same frame for 6 s
            loop.rig.clock.advance(0.5)
            loop.passes()
    assert [line["what"] for line in logs if line["event"] == "watch.sighting_ended"] == ["death"]
    loop.frame(with_dialog("ui.dialog.revive"))
    loop.turns()
    assert [alert.code for alert in loop.told(Alert)] == ["death"]


def test_the_same_thing_after_a_long_time_without_a_look_is_another():
    presence, death = Presence("death", 5.0), Sight(What.DEATH, 0.9)
    presence.seen(death, moment(1, 0.0))
    ended = presence.seen(death, moment(2, 60.0))  # nobody asked in between
    assert ended is not None
    assert (ended.sighting.number, ended.lasted_s) == (1, 0.0)
    assert presence.current is not None
    assert (presence.current.number, presence.current.frame_seq) == (2, 2)


@pytest.mark.parametrize(("session", "seconds"), [(2, 0.3), (1, 6.0)])
def test_what_a_detector_remembers_of_another_game_or_a_long_time_ago_does_not_count(session: int, seconds: float):
    watching = Watching("text_panel")
    assert watching.see(with_panel()) is None  # one look of two
    watching.clock.advance(seconds)
    assert watching.see(with_panel(), session=session) is None  # the first look again
    assert watching.see(with_panel(), session=session) == 1


def test_one_frame_that_stands_still_is_no_proof_of_a_lost_game():
    watching = Watching("lost_game")
    finder = watching.eye._look._screens[0][1]  # type: ignore[union-attr]
    searched: list[int] = []
    find = finder.find
    finder.find = lambda *args: (searched.append(1), find(*args))[1]  # type: ignore[method-assign]
    dialog = with_dialog("ui.login.disconnected_dialog", (490, 330))
    for _ in range(4):
        watching.clock.advance(2.0)
        watching.eye.look(view(dialog, 7, watching.clock.now(), NOW, has_player=False), watching.ended.append)
        assert watching.eye.current is None
    assert len(searched) == 1
    watching.seq = 7
    assert watching.see(dialog, has_player=False) == 1


def test_the_views_are_empty_without_a_client_area_and_know_the_session():
    loop = WatchedLoop()
    loop.frame(screen())
    views = loop.rig.vision.views
    first = views.newest()
    assert (first.frame_seq, first.session, first.has_player, first.minimap is None) == (1, 1, True, False)
    assert not first.image.flags.writeable
    assert first.minimap is not None
    assert not first.minimap.flags.writeable
    loop.rig.close_window()
    loop.rig.vision.capture.step()
    gone = views.newest()
    assert (gone.frame_seq, gone.image.size, gone.minimap, gone.has_player) == (0, 0, None, False)
    loop.rig.open_window()
    loop.rig.show()
    again = views.newest()
    assert (again.frame_seq, again.session) == (2, 2)


def test_a_return_to_the_jail_is_seen_also_when_the_looks_are_slow(monkeypatch: pytest.MonkeyPatch):
    watching = Watching("room_of_truth")
    slow = dataclasses.replace(watching.eye.plan, every_s=3.0)
    monkeypatch.setattr(watching.eye, "plan", slow)
    assert watching.see(jail(), 3) == 1
    assert watching.see(screen(), 21) is None  # a minute, and far fewer than legacy's 120 looks
    assert watching.see(jail(), 3) == 2


# --- looks that fail ---------------------------------------------------------------------------


def test_a_watcher_that_keeps_failing_is_off_until_a_look_succeeds_and_its_sighting_stays():
    watching = Watching("rune")
    assert watching.see(with_rune()) == 1
    look = watching.eye._look
    assert look is not None
    works = look.look
    with capture_logs() as logs:
        look.look = failing  # type: ignore[method-assign]
        watching.see(screen(), 2)
        assert watching.eye.facts.on
        watching.see(screen())
        assert (watching.eye.facts.on, watching.eye.facts.failed) == (False, True)
        for _ in range(30):  # two minutes and more
            watching.clock.advance(5.0)
            watching.see(screen())
        assert not watching.eye.is_due(view(screen(), 999, watching.clock.now() + 1.0, NOW))  # it tries less often
        assert watching.eye.current is not None
        assert watching.ended == []  # nobody knows whether the rune is gone
        look.look = works  # type: ignore[method-assign]
        watching.clock.advance(5.0)
        assert watching.see(with_rune()) == 1
    assert (watching.eye.facts.on, watching.eye.facts.failed) == (True, False)
    told = [line["event"] for line in logs]
    assert told.count("watch.watcher_off") == told.count("watch.watcher_back") == 1
    assert told.count("watch.look_failed") == 3  # once a minute


def test_a_failed_look_breaks_no_streak():
    watching = Watching("text_panel")
    look = watching.eye._look
    assert look is not None
    assert watching.see(with_panel()) is None
    works, look.look = look.look, failing  # type: ignore[method-assign]
    watching.see(with_panel())
    look.look = works  # type: ignore[method-assign]
    assert watching.see(with_panel()) == 1


def failing(_view: View) -> None:
    raise RuntimeError("no")


def test_one_watchers_fault_in_a_pass_costs_no_other(monkeypatch: pytest.MonkeyPatch):
    loop = WatchedLoop()
    eyes = {eye.plan.name: eye for eye in loop.rig.watchers._eyes}
    monkeypatch.setattr(eyes["death"], "look", lambda *_args: 1 / 0)
    monkeypatch.setattr(eyes["max_meso"], "unanswered", lambda _number: 1 / 0)
    with capture_logs() as logs:
        for _ in range(2):
            loop.frame(with_rune())
            loop.turns()
    assert len(loop.told(RuneDetected)) == 1
    assert {line["event"] for line in logs if line["log_level"] == "error"} == {
        "watch.turn_failed",
        "watch.hand_in_failed",
    }


@pytest.mark.parametrize("part", ["look", "load"])
def test_an_abort_goes_through_a_watcher(monkeypatch: pytest.MonkeyPatch, part: str):
    def abort(*_args: object) -> None:
        raise AbortedError("stop")

    watching = Watching("rune")
    if part == "look":
        monkeypatch.setattr(watching.eye._look, "look", abort)
        with pytest.raises(AbortedError):
            watching.see(screen())
    else:
        eye = Eye(dataclasses.replace(PLANS["rune"], load=abort), watching.clock)  # type: ignore[arg-type]
        with pytest.raises(AbortedError):
            eye.open(Kit(ASSETS))


# --- the order of a pass -----------------------------------------------------------------------


def test_a_pass_has_one_dear_look_and_every_dear_watcher_has_its_turn():
    loop = WatchedLoop()
    looks: list[str] = []
    for eye in loop.rig.watchers._eyes:
        look = eye.look
        eye.look = lambda view, tell, eye=eye, look=look: (looks.append(eye.plan.name), look(view, tell))[1]  # type: ignore[method-assign]
    loop.rig.clock.advance(0.5)
    loop.rig.show()
    seen = loop.rig.vision.views.newest()
    dear = {name for name, plan in PLANS.items() if plan.dear}
    assert loop.rig.watchers.run_pass(seen)
    assert looks[:4] == ["death", "max_meso", "room_of_truth", "rune"]
    assert (len(looks), looks[4] in dear) == (5, True)
    while loop.rig.watchers.run_pass(seen):
        pass
    assert sorted(looks[4:]) == sorted(dear)  # on the same frame, each once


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
    assert snapshot.models_missing == ()
    assert loop.rig.watchers._kit.models_missing == ()
    loop.rig.watchers._kit.models_missing = ("entry_notice_text",)
    loop.rig.loop.turn()
    snapshot = loop.rig.surface.snapshot()
    assert snapshot is not None
    assert snapshot.models_missing == ("entry_notice_text",)


# --- the switches ------------------------------------------------------------------------------


def test_every_watcher_has_a_switch_and_each_is_on():
    assert set(WatchersSection.model_fields) == set(PLANS)
    assert all(AgentSettings().watchers.looks(name) for name in PLANS)
    assert not WatchersSection(rune=False).looks("rune")
