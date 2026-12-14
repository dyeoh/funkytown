"""The calibration rules as timelines on a fake clock, the tracker, and its place on the capture worker."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_core.timing import Deadline, FakeClock
from maple_vision.capture.backend import ClientGeometry, FakeBackend
from maple_vision.capture.service import CaptureService
from maple_vision.frames import Frame, FrameBuffer
from maple_vision.minimap.box import Box
from maple_vision.minimap.cache import MapBoxStore
from maple_vision.minimap.calibration import (
    Calibration,
    CalibrationContext,
    GamePhase,
    MinimapCalibrator,
    Source,
)
from maple_vision.minimap.finder import DEFAULT_SETTINGS
from maple_vision.minimap.player import PlayerMatcher
from maple_vision.minimap.tracker import NO_FRAME, MinimapTracker, OutputSlot, TrackContext, TrackerOutput
from structlog.testing import capture_logs
from test_vision_minimap import marker_sprite

BACKGROUND, STROKE = 40, (230, 230, 230)
CLIENT = (1366, 768)
LABORATORY = Box(9, 70, 249, 145)  # the picture inside the border _screen draws by default
SUNKEN_RUINS = Box(9, 70, 194, 144)  # ... and inside the narrower one
PRE_GAME, IN_GAME, FARMING = GamePhase.PRE_GAME, GamePhase.IN_GAME, GamePhase.FARMING


def _screen(
    border: tuple[int, int, int, int] | None = (7, 68, 250, 146), marker: tuple[int, int] | None = None
) -> np.ndarray:
    """A client image with a minimap border drawn at ``border`` and the marker at ``marker`` (screen pixels)."""
    image = np.full((CLIENT[1], CLIENT[0], 3), BACKGROUND, np.uint8)
    if border is not None:
        cv2.rectangle(image, border[:2], border[2:], STROKE, 2)
    if marker is not None:
        sprite = marker_sprite()
        patch = image[marker[1] : marker[1] + 10, marker[0] : marker[0] + 10]
        patch[sprite[..., 3] > 0] = sprite[..., :3][sprite[..., 3] > 0]
    return image


NARROWER = (7, 68, 195, 145)  # another map's minimap
LOGIN_PANEL = (3, 3, 338, 189)  # reaches the top of the screen: not a minimap
SCENERY = (300, 100, 450, 220)  # in mid-screen: not a minimap


class Rig:
    """A calibrator on a fake clock, fed one frame per ``step``."""

    def __init__(self, tmp_path: Path, *, with_store: bool = True) -> None:
        self.clock = FakeClock(100.0)
        self.maps = tmp_path / "maps"
        self.store = MapBoxStore(self.maps, DEFAULT_SETTINGS.fingerprint()) if with_store else None
        self.calibrator = MinimapCalibrator(self.store, clock=self.clock)
        self.seq = 0

    def frame(self, image: np.ndarray) -> Frame:
        self.seq += 1
        return Frame(image, self.seq, self.clock.now())

    def step(
        self, image: np.ndarray, phase: GamePhase = FARMING, map_key: str | None = "lockeddoor", session: int = 1
    ) -> Calibration | None:
        return self.calibrator.step(self.frame(image), CalibrationContext(phase, map_key, session))

    def after(
        self, seconds: float, image: np.ndarray, phase: GamePhase = FARMING, **context: object
    ) -> Calibration | None:
        self.clock.advance(seconds)
        return self.step(image, phase, **context)  # type: ignore[arg-type]

    def saved_maps(self) -> list[str]:
        return sorted(path.stem for path in self.maps.glob("*.json")) if self.maps.exists() else []


# --- before the game ----------------------------------------------------------------------


def test_before_the_game_any_box_is_taken_and_the_cache_is_left_alone(tmp_path: Path):
    rig = Rig(tmp_path)
    assert rig.store is not None
    rig.store.save("lockeddoor", SUNKEN_RUINS, CLIENT)
    first = rig.step(_screen(LOGIN_PANEL), PRE_GAME)
    assert first is not None
    assert first.source is Source.PROVISIONAL
    assert first.saved is False
    assert first.box.top < DEFAULT_SETTINGS.min_top_px  # a box no minimap could have
    assert rig.after(30.0, _screen(LOGIN_PANEL), PRE_GAME) is first  # it stands for as long as the login lasts
    assert rig.store.load("lockeddoor", CLIENT) == SUNKEN_RUINS


def test_once_in_game_the_minimap_is_measured_after_the_map_has_drawn(tmp_path: Path):
    rig = Rig(tmp_path)
    provisional = rig.step(_screen(LOGIN_PANEL), PRE_GAME)
    assert rig.after(1.0, _screen(), IN_GAME) is provisional  # in game: the settle time starts now
    assert rig.after(2.9, _screen(), IN_GAME) is provisional
    with capture_logs() as logs:
        measured = rig.after(0.2, _screen(), IN_GAME)
    assert measured is not None
    assert (measured.box, measured.source) == (LABORATORY, Source.MEASURED)
    assert {"event": "minimap.recalibrating", "reason": "in_game", "log_level": "info"} in logs


def test_the_settle_time_counts_from_the_first_moment_in_game_even_across_a_step_back(tmp_path: Path):
    rig = Rig(tmp_path)
    provisional = rig.step(_screen(LOGIN_PANEL), PRE_GAME)
    rig.after(1.0, _screen(), IN_GAME)
    assert rig.after(1.0, _screen(LOGIN_PANEL), PRE_GAME) is provisional
    measured = rig.after(2.0, _screen(), IN_GAME)  # 3 s after the first moment in game, as the legacy bot counts
    assert measured is not None
    assert measured.source is Source.MEASURED


# --- the cache ----------------------------------------------------------------------------


def test_in_game_the_maps_saved_box_is_used(tmp_path: Path):
    rig = Rig(tmp_path)
    assert rig.store is not None
    rig.store.save("lockeddoor", LABORATORY, CLIENT)
    calibration = rig.step(_screen(), IN_GAME)
    assert calibration is not None
    assert (calibration.box, calibration.source, calibration.saved) == (LABORATORY, Source.CACHED, True)
    assert rig.after(600.0, _screen()) is calibration  # nothing makes a cached box due again
    assert rig.calibrator.count == 1


def test_a_saved_box_gives_way_when_the_screen_shows_another_minimap(tmp_path: Path):
    rig = Rig(tmp_path)
    assert rig.store is not None
    rig.store.save("lockeddoor", SUNKEN_RUINS, CLIENT)  # saved for this map by mistake, or before a client update
    with capture_logs() as logs:
        calibration = rig.step(_screen(), IN_GAME)
    assert calibration is not None
    assert (calibration.box, calibration.source, calibration.saved) == (LABORATORY, Source.MEASURED, False)
    assert ("minimap.cache_rejected", "screen_differs") in [(entry["event"], entry.get("reason")) for entry in logs]
    assert rig.store.load("lockeddoor", CLIENT) == SUNKEN_RUINS  # not overwritten until a measurement is confirmed


def test_a_saved_box_is_kept_while_nothing_can_be_measured_on_screen(tmp_path: Path):
    rig = Rig(tmp_path)
    assert rig.store is not None
    rig.store.save("lockeddoor", LABORATORY, CLIENT)
    calibration = rig.step(_screen(None), IN_GAME)  # the corner is covered
    assert calibration is not None
    assert (calibration.box, calibration.source) == (LABORATORY, Source.CACHED)


def test_a_saved_box_no_minimap_could_have_is_ignored(tmp_path: Path):
    rig = Rig(tmp_path)
    assert rig.store is not None
    rig.store.save("lockeddoor", Box(10, 32, 40, 62), CLIENT)
    calibration = rig.step(_screen(), IN_GAME)
    assert calibration is not None
    assert (calibration.box, calibration.source) == (LABORATORY, Source.MEASURED)


def test_the_cache_is_read_under_the_map_the_context_names(tmp_path: Path):
    rig = Rig(tmp_path)
    assert rig.store is not None
    rig.store.save("sunkenruins3", SUNKEN_RUINS, CLIENT)
    # After a swap the screen shows the Laboratory and the context names it: the old map's box is not read.
    calibration = rig.step(_screen(), IN_GAME, map_key="lockeddoor")
    assert calibration is not None
    assert (calibration.box, calibration.source) == (LABORATORY, Source.MEASURED)
    assert rig.store.load("sunkenruins3", CLIENT) == SUNKEN_RUINS


# --- measuring and saving -----------------------------------------------------------------


def test_a_fresh_box_is_saved_once_a_second_measurement_agrees(tmp_path: Path):
    rig = Rig(tmp_path)
    first = rig.step(_screen())
    assert first is not None
    assert (first.source, first.saved) == (Source.MEASURED, False)
    assert rig.saved_maps() == []
    assert rig.after(0.9, _screen()) is first  # too soon for the second measurement
    second = rig.after(0.2, _screen())
    assert second is not None
    assert (second.box, second.source, second.saved) == (LABORATORY, Source.MEASURED, True)
    assert rig.saved_maps() == ["lockeddoor"]
    assert (rig.maps / "lockeddoor_minimap.png").exists()
    assert rig.after(600.0, _screen()) is second  # confirmed: it stands
    assert rig.calibrator.count == 2


def test_a_second_measurement_that_disagrees_is_not_saved_and_starts_the_count_again(tmp_path: Path):
    rig = Rig(tmp_path)
    rig.step(_screen())
    second = rig.after(1.1, _screen(NARROWER))  # a torn or covered frame, or the map changed
    assert second is not None
    assert (second.box, second.saved) == (SUNKEN_RUINS, False)
    assert rig.saved_maps() == []
    third = rig.after(1.1, _screen(NARROWER))
    assert third is not None
    assert third.saved is True
    assert rig.store is not None
    assert rig.store.load("lockeddoor", CLIENT) == SUNKEN_RUINS


def test_a_box_measured_while_not_farming_is_saved_only_after_farming_starts(tmp_path: Path):
    rig = Rig(tmp_path)
    in_town = rig.step(_screen(), IN_GAME)
    assert in_town is not None
    assert rig.after(60.0, _screen(), IN_GAME) is in_town  # in town it is used and never saved
    assert rig.saved_maps() == []
    first = rig.after(1.0, _screen(), FARMING)  # farming: measured for the routine's map
    assert first is not None
    assert first is not in_town
    assert first.saved is False
    second = rig.after(1.1, _screen(), FARMING)
    assert second is not None
    assert second.saved is True
    assert rig.saved_maps() == ["lockeddoor"]


def test_without_a_store_a_confirmed_box_is_not_measured_for_ever(tmp_path: Path):
    rig = Rig(tmp_path, with_store=False)
    rig.step(_screen())
    second = rig.after(1.1, _screen())
    assert second is not None
    assert second.saved is False
    assert rig.after(600.0, _screen()) is second
    assert rig.calibrator.count == 2


def test_with_no_map_named_nothing_is_saved(tmp_path: Path):
    rig = Rig(tmp_path)
    rig.step(_screen(), map_key=None)
    second = rig.after(1.1, _screen(), map_key=None)
    assert second is not None
    assert second.saved is False
    assert rig.saved_maps() == []


# --- nothing that can be a minimap --------------------------------------------------------


def test_a_box_that_cannot_be_a_minimap_is_used_doubtfully_and_measured_again(tmp_path: Path):
    rig = Rig(tmp_path)
    with capture_logs() as logs:
        doubtful = rig.step(_screen(SCENERY))
    assert doubtful is not None
    assert (doubtful.source, doubtful.saved) == (Source.DOUBTFUL, False)
    assert "minimap.box_doubtful" in [entry["event"] for entry in logs]
    assert rig.after(4.9, _screen(SCENERY)) is doubtful
    again = rig.after(0.2, _screen())  # the menu is gone
    assert again is not None
    assert (again.box, again.source) == (LABORATORY, Source.MEASURED)
    assert rig.saved_maps() == []


def test_a_doubtful_box_is_never_saved_however_often_it_is_measured(tmp_path: Path):
    rig = Rig(tmp_path)
    rig.step(_screen(SCENERY))
    for _ in range(4):
        calibration = rig.after(5.1, _screen(SCENERY))
        assert calibration is not None
        assert calibration.source is Source.DOUBTFUL
    assert rig.saved_maps() == []


def test_a_doubtful_retry_measures_the_screen_even_if_the_map_has_a_saved_box(tmp_path: Path):
    rig = Rig(tmp_path)
    rig.step(_screen(SCENERY))
    assert rig.store is not None
    rig.store.save("lockeddoor", SUNKEN_RUINS, CLIENT)
    again = rig.after(5.1, _screen())
    assert again is not None
    assert (again.box, again.source) == (LABORATORY, Source.MEASURED)


def test_no_box_at_all_is_no_calibration_and_is_looked_for_again_after_a_pause(tmp_path: Path):
    rig = Rig(tmp_path)
    assert rig.step(_screen(None)) is None
    assert rig.after(0.9, _screen()) is None  # within the pause even a good frame is not looked at
    found = rig.after(0.2, _screen())
    assert found is not None
    assert found.box == LABORATORY
    assert rig.calibrator.count == 1


# --- calibrating again --------------------------------------------------------------------


def test_a_request_is_answered_on_the_next_frame_and_numbered(tmp_path: Path):
    rig = Rig(tmp_path)
    assert rig.store is not None
    rig.store.save("lockeddoor", LABORATORY, CLIENT)
    first = rig.step(_screen(), IN_GAME)
    assert first is not None
    assert first.generation == 0
    generation = rig.calibrator.request("user_asked")
    assert generation == 1
    assert rig.calibrator.current is first  # until the next frame the old one is in force
    with capture_logs() as logs:
        second = rig.step(_screen(), IN_GAME)
    assert second is not None
    assert second is not first
    assert (second.generation, second.source) == (1, Source.CACHED)
    assert {"event": "minimap.recalibrating", "reason": "user_asked", "log_level": "info"} in logs
    assert rig.step(_screen(), IN_GAME) is second  # answered once


def test_a_fresh_request_measures_the_screen_instead_of_reading_the_cache(tmp_path: Path):
    rig = Rig(tmp_path)
    assert rig.store is not None
    rig.store.save("lockeddoor", LABORATORY, CLIENT)
    rig.step(_screen(), IN_GAME)
    rig.calibrator.request("content_reload", fresh=True)
    rig.calibrator.request("user_asked")  # a later plain request does not undo the fresh one
    calibration = rig.step(_screen(), IN_GAME)
    assert calibration is not None
    assert (calibration.source, calibration.generation) == (Source.MEASURED, 2)


def test_a_request_made_while_no_box_can_be_found_stays_open_until_one_is(tmp_path: Path):
    rig = Rig(tmp_path)
    rig.step(_screen(), IN_GAME)
    generation = rig.calibrator.request("content_reload", fresh=True)
    assert rig.step(_screen(None), IN_GAME) is None
    assert rig.calibrator.current is None
    found = rig.after(1.1, _screen(), IN_GAME)
    assert found is not None
    assert found.generation == generation


def test_a_request_ends_the_pause_after_a_failed_search(tmp_path: Path):
    rig = Rig(tmp_path)
    assert rig.step(_screen(None)) is None
    rig.calibrator.request("user_asked")
    assert rig.step(_screen()) is not None


def test_another_client_size_or_capture_session_means_calibrating_again(tmp_path: Path):
    rig = Rig(tmp_path)
    assert rig.store is not None
    rig.store.save("lockeddoor", LABORATORY, CLIENT)
    first = rig.step(_screen(), IN_GAME)
    with capture_logs() as logs:
        restarted = rig.step(_screen(), IN_GAME, session=2)
    assert restarted is not first
    assert restarted is not None
    assert (restarted.session, restarted.frame_seq) == (2, 2)  # made on the new session's own frame
    smaller = np.full((600, 800, 3), BACKGROUND, np.uint8)
    cv2.rectangle(smaller, (7, 68), (250, 146), STROKE, 2)
    with capture_logs() as more:
        resized = rig.step(smaller, IN_GAME, session=2)
    assert resized is not None
    assert resized.client_size == (800, 600)
    assert resized.source is Source.MEASURED  # the saved box is for another client size
    reasons = [entry["reason"] for entry in logs + more if entry["event"] == "minimap.recalibrating"]
    assert reasons == ["session_restarted", "client_resized"]


def test_dropping_the_calibration_leaves_none_until_the_next_frame(tmp_path: Path):
    rig = Rig(tmp_path)
    rig.step(_screen(None))  # a failed search: a pause is running
    rig.step(_screen(), IN_GAME)
    rig.calibrator.drop("no_client_area")
    assert rig.calibrator.current is None
    assert rig.step(_screen(), IN_GAME) is not None  # no pause is carried over


# --- the tracker --------------------------------------------------------------------------


class TrackerRig:
    """A tracker on a fake clock whose phase and map a test sets."""

    def __init__(self, tmp_path: Path) -> None:
        self.clock = FakeClock(100.0)
        self.phase: GamePhase = FARMING
        self.map_key: str | None = "lockeddoor"
        self.calibrator = MinimapCalibrator(MapBoxStore(tmp_path / "maps"), clock=self.clock)
        self.tracker = MinimapTracker(
            self.calibrator,
            PlayerMatcher(marker_sprite()),
            lambda: TrackContext(self.phase, self.map_key),
            clock=self.clock,
        )
        self.seq = 0

    def frame(self, image: np.ndarray, session: int = 1) -> TrackerOutput:
        self.seq += 1
        self.tracker.on_frame(Frame(image, self.seq, self.clock.now()), session)
        output = self.tracker.outputs.latest()
        assert output is not None
        return output


def test_every_frame_gets_an_output_with_the_calibration_the_picture_and_the_position(tmp_path: Path):
    rig = TrackerRig(tmp_path)
    image = _screen(marker=(100, 100))
    output = rig.frame(image)
    assert (output.seq, output.frame_seq, output.captured_at) == (1, 1, 100.0)
    assert output.calibration is not None
    assert output.calibration.box == LABORATORY
    assert output.picture is not None
    assert output.picture.shape == (75, 240, 3)
    assert np.shares_memory(output.picture, image)  # cut from the frame, not copied
    position = output.position
    assert position is not None
    assert position.x_px == pytest.approx(100 + 5 - LABORATORY.left, abs=0.5)
    assert position.y_px == pytest.approx(100 + 5 - LABORATORY.top, abs=0.5)
    assert position.rel_x == pytest.approx(position.x_px / 240)
    assert position.rel_y == pytest.approx(position.y_px / 240)
    assert position.minimap_width == 240
    assert (output.last_known, output.last_seen_at, output.found_count) == (position, 100.0, 1)


def test_a_frame_without_the_marker_has_no_position_but_keeps_the_last_known_one(tmp_path: Path):
    rig = TrackerRig(tmp_path)
    seen = rig.frame(_screen(marker=(100, 100)))
    rig.clock.advance(0.03)
    missed = rig.frame(_screen())
    assert missed.position is None
    assert missed.last_known is seen.position
    assert (missed.last_seen_at, missed.found_count) == (100.0, 1)
    rig.clock.advance(0.03)
    again = rig.frame(_screen(marker=(120, 100)))
    assert again.position is not None
    assert again.position is again.last_known
    assert again.found_count == 2


def test_without_a_calibration_there_is_an_output_with_nothing_in_it(tmp_path: Path):
    rig = TrackerRig(tmp_path)
    output = rig.frame(_screen(None))
    assert (output.frame_seq, output.calibration, output.picture, output.position) == (1, None, None, None)


def test_a_marker_missing_for_a_while_is_reported_once_and_again_when_it_is_back(tmp_path: Path):
    rig = TrackerRig(tmp_path)
    rig.frame(_screen(marker=(100, 100)))
    with capture_logs() as logs:
        for _ in range(100):  # 3 s without the marker
            rig.clock.advance(0.03)
            rig.frame(_screen())
        rig.clock.advance(0.03)
        rig.frame(_screen(marker=(100, 100)))
    events = [entry["event"] for entry in logs if entry["event"].startswith("minimap.player")]
    assert events == ["minimap.player_lost", "minimap.player_found"]
    assert logs[-1]["missing_s"] == pytest.approx(3.0, abs=0.1)


def test_a_miss_or_two_is_not_reported(tmp_path: Path):
    rig = TrackerRig(tmp_path)
    rig.frame(_screen(marker=(100, 100)))
    with capture_logs() as logs:
        for marker in (None, None, (100, 100), None, (100, 100)):
            rig.clock.advance(0.03)
            rig.frame(_screen(marker=marker))
    assert [entry["event"] for entry in logs if entry["event"].startswith("minimap.player")] == []


def test_before_the_game_a_missing_marker_is_neither_counted_nor_reported(tmp_path: Path):
    rig = TrackerRig(tmp_path)
    rig.phase = PRE_GAME
    with capture_logs() as logs:
        for _ in range(100):
            rig.clock.advance(0.03)
            rig.frame(_screen(LOGIN_PANEL))
        rig.clock.advance(60.0)
        rig.frame(_screen(LOGIN_PANEL))
    assert [entry["event"] for entry in logs if entry["event"] == "minimap.player_lost"] == []
    assert rig.tracker.snapshot is not None
    assert (rig.tracker.snapshot.frames_per_s, rig.tracker.snapshot.missed) == (0.0, 0)


def test_each_minute_is_summed_up(tmp_path: Path):
    rig = TrackerRig(tmp_path)
    with capture_logs() as logs:
        for index in range(480):  # 60 s at 8 frames a second; the marker is gone for the last 6 s
            rig.clock.advance(0.125)
            rig.frame(_screen(marker=(100, 100) if index < 432 else None))
    snapshot = rig.tracker.snapshot
    assert snapshot is not None
    assert (snapshot.window_s, snapshot.frames_per_s, snapshot.samples_per_s) == (60.0, 8.0, 7.2)
    assert (snapshot.missed, snapshot.lost, snapshot.calibrations) == (48, 1, 2)  # measured, then confirmed
    stats = [entry for entry in logs if entry["event"] == "minimap.stats"]
    assert len(stats) == 1
    assert (stats[0]["missed_count"], stats[0]["lost_count"], stats[0]["calibration_count"]) == (48, 1, 2)


def test_when_the_client_area_is_gone_the_calibration_is_dropped_and_said_once(tmp_path: Path):
    rig = TrackerRig(tmp_path)
    rig.frame(_screen(marker=(100, 100)))
    rig.tracker.on_idle(capturing=True)  # a quiet turn: nothing changes
    assert rig.tracker.outputs.latest().seq == 1  # type: ignore[union-attr]
    rig.clock.advance(1.0)
    rig.tracker.on_idle(capturing=False)  # minimised
    output = rig.tracker.outputs.latest()
    assert output is not None
    assert (output.seq, output.frame_seq, output.calibration, output.captured_at) == (2, NO_FRAME, None, 101.0)
    assert output.last_known is not None  # where the player last was is still known
    rig.tracker.on_idle(capturing=False)
    assert rig.tracker.outputs.latest() is output  # said once
    assert rig.frame(_screen(marker=(100, 100))).calibration is not None  # restored: calibrated on its first frame


def test_the_sprite_is_scaled_to_the_client(tmp_path: Path):
    rig = TrackerRig(tmp_path)
    seen: list[tuple[float, float]] = []
    matcher = rig.tracker._matcher
    real_match = matcher.match
    matcher.match = lambda picture, scale=(1.0, 1.0): seen.append(scale) or real_match(picture, scale)  # type: ignore[method-assign]
    rig.frame(_screen())
    assert seen == [(1.0, 1.0)]
    bigger = np.full((960, 1708, 3), BACKGROUND, np.uint8)
    cv2.rectangle(bigger, (7, 68), (250, 146), STROKE, 2)
    rig.frame(bigger)
    assert seen[-1] == pytest.approx((1708 / 1366, 1.25))


def test_a_request_to_calibrate_again_reaches_the_calibrator(tmp_path: Path):
    rig = TrackerRig(tmp_path)
    first = rig.frame(_screen()).calibration
    generation = rig.tracker.calibrator.request("user_asked")
    second = rig.frame(_screen()).calibration
    assert second is not None
    assert second is not first
    assert second.generation == generation


# --- waiting for an output ----------------------------------------------------------------


def _output(seq: int) -> TrackerOutput:
    return TrackerOutput(seq, None, 0.0, None, None, None, None, None, 0)


def test_a_reader_gets_the_latest_output_or_waits_for_a_newer_one():
    slot = OutputSlot()
    clock = FakeClock()
    assert slot.latest() is None
    assert slot.wait_newer(0, Deadline.after(0.05, clock)) is None
    assert clock.now() == pytest.approx(0.05)
    first = _output(1)
    slot.publish(first)
    assert slot.latest() is first
    assert slot.wait_newer(0, Deadline.after(0.05, clock)) is first
    assert slot.wait_newer(1, Deadline.after(0.05, clock)) is None
    slot.publish(_output(2))
    newer = slot.wait_newer(1, Deadline.after(0.05, clock))
    assert newer is not None
    assert newer.seq == 2


# --- on the capture worker ----------------------------------------------------------------

GEOMETRY = ClientGeometry(width=1366, height=768, screen_left=0, screen_top=0, offset_x=0, offset_y=0)


class Recorder:
    """A tracker that writes down what the service tells it, and can be made to fail."""

    def __init__(self, buffer: FrameBuffer) -> None:
        self.buffer = buffer
        self.calls: list[tuple[object, ...]] = []
        self.failing = False

    def on_frame(self, frame: Frame, session: int) -> None:
        latest = self.buffer.latest()
        self.calls.append(("frame", frame.seq, session, latest is frame))
        if self.failing:
            raise RuntimeError("tracker broke")

    def on_idle(self, *, capturing: bool) -> None:
        self.calls.append(("idle", capturing))
        if self.failing:
            raise RuntimeError("tracker broke")


def _bgra(image: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(image, cv2.COLOR_BGR2BGRA)


class ServiceRig:
    def __init__(self) -> None:
        self.clock = FakeClock(100.0)
        self.buffer = FrameBuffer()
        self.recorder = Recorder(self.buffer)
        self.backend: FakeBackend | None = FakeBackend(GEOMETRY)
        self.service = CaptureService(lambda: self.backend, self.buffer, clock=self.clock, trackers=[self.recorder])


def test_the_worker_calls_a_tracker_after_publishing_each_frame_and_on_quiet_turns():
    rig = ServiceRig()
    assert rig.backend is not None
    rig.service.step()  # opens the backend; no image yet
    assert rig.recorder.calls == [("idle", True)]
    rig.backend.emit(_bgra(_screen()), captured_at=100.0)
    rig.service.step()
    assert rig.recorder.calls[-1] == ("frame", 1, 1, True)  # the frame was already the buffer's latest
    rig.backend.geometry = None  # minimised
    rig.service.step()
    rig.service.step()
    assert rig.recorder.calls[-1] == ("idle", False)


def test_with_no_source_a_tracker_is_told_there_is_nothing_to_capture():
    rig = ServiceRig()
    rig.backend = None
    rig.service.step()
    assert rig.recorder.calls == [("idle", False)]


def test_a_tracker_that_raises_is_reported_once_and_frames_keep_coming():
    rig = ServiceRig()
    assert rig.backend is not None
    rig.service.step()
    rig.recorder.failing = True
    with capture_logs() as logs:
        for index in range(3):
            rig.backend.emit(_bgra(_screen()), captured_at=100.0 + index)
            rig.service.step()
    assert [entry["event"] for entry in logs] == ["capture.tracker_failed"]
    assert logs[0]["tracker"] == "Recorder"
    assert rig.buffer.latest().seq == 3  # type: ignore[union-attr]
    assert rig.service.sessions == 1  # it did not cost the capture session
    rig.recorder.failing = False
    rig.backend.emit(_bgra(_screen()), captured_at=104.0)
    rig.service.step()
    rig.recorder.failing = True
    with capture_logs() as again:
        rig.backend.emit(_bgra(_screen()), captured_at=105.0)
        rig.service.step()
    assert [entry["event"] for entry in again] == ["capture.tracker_failed"]  # a new streak is reported again


def test_the_minimap_tracker_runs_on_the_worker_from_capture_to_position(tmp_path: Path):
    clock = FakeClock(100.0)
    buffer = FrameBuffer()
    calibrator = MinimapCalibrator(MapBoxStore(tmp_path / "maps"), clock=clock)
    tracker = MinimapTracker(
        calibrator, PlayerMatcher(marker_sprite()), lambda: TrackContext(FARMING, "lockeddoor"), clock=clock
    )
    backend = FakeBackend(GEOMETRY)
    service = CaptureService(lambda: backend, buffer, clock=clock, trackers=[tracker])
    service.step()
    backend.emit(_bgra(_screen(marker=(100, 100))), captured_at=100.0)
    service.step()
    output = tracker.outputs.latest()
    frame = buffer.latest()
    assert output is not None
    assert frame is not None
    assert output.frame_seq == frame.seq
    assert output.position is not None
    assert output.calibration is not None
    assert output.calibration.session == service.sessions
