"""The parts of the watch-only check on made logs and figures: the comparison, the guard, the verdict."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from legacy_standin import capture_line, log_line
from maple_agent.settings import WatchersSection
from maple_agent.watch import What
from maple_agent.watch_check import Comparison, Floors, Guard, compare
from maple_agent.watch_check.agent_page import parse_metrics, sighting_of
from maple_agent.watch_check.compare import RULES
from maple_agent.watch_check.criteria import Criterion, Evidence, Result, judge, verdict
from maple_agent.watch_check.legacy import LegacyCapture, LegacyLine, LegacyStatus, capture_rates, dated
from maple_agent.watch_check.quiet import QuietMinute
from maple_agent.watch_check.record import MIN_PAIRS, Record, Series, position_agreement, rates_json
from maple_agent.watch_check.sightings import AgentSighting, log_records, seen_in_log, servable_log, together, whole_ms
from maple_agent.watch_check.story import Story
from maple_agent.watch_check.summary import ABORTED, COMPLETE, RUNNING, Findings, summarize
from maple_contracts.api.v1 import CaptureBackendName, CaptureInfo, EventEnvelope, LieDetectorDetected
from maple_contracts.common import BuildStamp
from maple_core.timing import FakeClock

NOON = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
FARMING = LegacyStatus(state="Enabled", capture=LegacyCapture(images_per_s=29.0))


def after(seconds: float) -> datetime:
    return NOON + timedelta(seconds=seconds)


def said(seconds: float, text: str) -> LegacyLine:
    return LegacyLine(after(seconds), text)


def saw(seconds: float, what: What = What.CAPTCHA, seq: int = 7) -> AgentSighting:
    return AgentSighting(what.value, after(seconds), seq, 0.91, in_events=True)


def kind_of(name: str, lines: list[LegacyLine], sightings: list[AgentSighting]) -> Comparison:
    return next(kind for kind in compare(lines, sightings) if kind.kind == name)


CAPTCHA = "[LieDetector] Captcha detected (score=0.95) - stopping the bot and solving"
RUNE = "[Rune] Target position: (0.747, 0.088)"


# --- the comparison ----------------------------------------------------------------------------


def test_a_lie_detector_both_have_seen_is_matched_and_one_only_one_has_seen_is_told():
    lines = [said(10, CAPTCHA), said(500, CAPTCHA)]
    kind = kind_of("captcha", lines, [saw(9.2, seq=70), saw(900, seq=90)])
    assert (kind.legacy_count, kind.agent_count, len(kind.matched)) == (2, 2, 1)
    assert [line.at for line in kind.only_legacy] == [after(500)]
    assert [sighting.frame_seq for sighting in kind.only_agent] == [90]
    told = kind.as_json()
    assert told["pairs"][0]["agent_first_s"] == 0.8  # type: ignore[index]
    assert told["only_legacy"][0]["line"] == CAPTCHA  # type: ignore[index]
    assert told["only_agent"][0]["score"] == 0.91  # type: ignore[index]


@pytest.mark.parametrize(("apart", "matched"), [(5.0, 1), (-5.0, 1), (5.001, 0), (-5.001, 0)])
def test_the_tolerance_of_a_lie_detector_ends_at_five_seconds_on_both_sides(apart: float, matched: int):
    assert len(kind_of("captcha", [said(100, CAPTCHA)], [saw(100 + apart)]).matched) == matched


def test_one_sighting_answers_one_line_only_and_two_close_ones_answer_two():
    lines = [said(10, CAPTCHA), said(13, "[Starburst] the captcha opened - answering it")]
    assert len(kind_of("captcha", lines, [saw(11)]).matched) == 1
    assert len(kind_of("captcha", lines, [saw(8), saw(12)]).matched) == 2  # the first line must leave the later one


@pytest.mark.parametrize(("walked_after", "matched"), [(0.0, 1), (420.0, 1), (420.5, 0), (-5.0, 1), (-6.0, 0)])
def test_a_rune_is_matched_with_the_walk_to_it_minutes_later(walked_after: float, matched: int):
    kind = kind_of("rune", [said(1000 + walked_after, RUNE)], [saw(1000, What.RUNE)])
    assert len(kind.matched) == matched


def test_a_second_try_at_the_same_rune_is_no_second_rune_and_the_newest_sighting_counts():
    lines = [said(100, RUNE), said(190, RUNE)]
    kind = kind_of("rune", lines, [saw(20, What.RUNE, 2)])
    assert (kind.legacy_count, kind.agent_count, len(kind.matched)) == (2, 1, 2)
    kind = kind_of("rune", lines[:1], [saw(20, What.RUNE, 2), saw(90, What.RUNE, 9)])
    assert [pair.agent.frame_seq for pair in kind.matched] == [9]
    assert [sighting.frame_seq for sighting in kind.only_agent] == [2]


def test_every_line_of_the_readmes_table_has_its_rule_and_every_sight_a_kind():
    assert {what for rule in RULES for what in rule.whats} == set(What)
    lines = {
        "clicker": "[Starburst] Lie Detector notice (score=0.57, tilt=+1, text=+0.90) at (414, 499)",
        "figure": "[LieDetector] figure minigame window (score=1.00) - stopping",
        "violetta": "[LieDetector] violetta minigame window (score=1.00) - stopping",
        "room_of_truth": "[RoomOfTruth] Jailed (Time Remaining board on a dark map)",
        "death": "[Revive] Death detected. Attempting to revive.",
        "max_meso": "[MaxMeso] Confirmed message (3 strong hits, last=0.933)",
        "client_error": '[ServerMonitor] Client error dialog: "gone" -- closing it',
        "lost_connection": "[Notifier] Login screen detected: the server disconnected. Logging in again...",
    }
    for name, text in lines.items():
        assert kind_of(name, [said(1, text)], []).legacy_count == 1, name
    assert kind_of("captcha", [said(1, "[LieDetector] False alarm (gone before a reading)")], []).legacy_count == 0


def test_an_hour_with_nothing_in_it_compares_to_nothing():
    kinds = compare([said(1, "[Bot] farming")], [])
    assert all((kind.legacy_count, kind.agent_count) == (0, 0) for kind in kinds)


# --- the logs ----------------------------------------------------------------------------------


def test_a_logs_times_get_their_dates_over_midnight():
    now = datetime(2026, 12, 27, 0, 1, tzinfo=UTC)
    lines = ["[23:59:58.500] one", "no time", "[00:00:30.000] two", "[00:00:29.990] three", "[00:01:02.000] four"]
    made = dated(lines, now)
    assert [line.text for line in made] == ["one", "two", "three", "four"]
    assert made[0].at == datetime(2026, 12, 26, 23, 59, 58, 500_000, tzinfo=UTC)
    assert {line.at.day for line in made[1:]} == {27}


def test_the_capture_rate_is_read_from_the_log_with_and_without_colours():
    plain = capture_line(NOON, 29.3)
    coloured = plain.replace("images_per_s=29.3", "\x1b[36mimages_per_s\x1b[0m=\x1b[35m29.3\x1b[0m")
    lines = dated([plain, coloured, log_line(NOON, "images_per_s=1.0")], NOON)
    assert [rate for _, rate in capture_rates(lines)] == [29.3, 29.3]


def agent_log(folder: Path, *records: dict[str, object]) -> Path:
    file = folder / "agent.log"
    file.write_text("".join(json.dumps(record) + "\n" for record in records) + '{"event": "cut sh', encoding="utf-8")
    return file


def test_events_and_log_lines_of_one_sighting_are_one(tmp_path: Path):
    seen_at = after(1.2345678)
    event = LieDetectorDetected(ts=seen_at, variant="captcha", frame_seq=5, score=0.9)
    from_event = sighting_of(EventEnvelope(seq=1, stream_id="s", event=event))
    assert from_event is not None
    line = {"event": "watch.seen", "what": "captcha", "timestamp": after(2).isoformat(), "frame_seq": 5, "score": 0.9}
    line["seen_at"] = seen_at.isoformat(timespec="milliseconds")
    rune = {**line, "what": "rune", "seen_at": after(9).isoformat(timespec="milliseconds")}
    old = {**line, "timestamp": after(-50).isoformat()}
    records = list(log_records(agent_log(tmp_path, old, line, rune), NOON))
    [captcha, only_logged] = together([from_event], seen_in_log(records))
    assert (captcha.at, captcha.in_events, captcha.in_log) == (whole_ms(seen_at), True, True)
    assert (only_logged.what, only_logged.in_events, only_logged.in_log) == ("rune", False, True)


def test_the_served_log_has_no_token_and_no_users_folder_and_is_bounded(tmp_path: Path):
    record = {"timestamp": after(1).isoformat(), "event": "api.token_created", "token_fingerprint": "ab12cd34"}
    start = {"timestamp": after(1).isoformat(), "event": "agent.starting", "data_folder": "C:\\Users\\somebody"}
    records = list(log_records(agent_log(tmp_path, record, start), NOON))
    text = servable_log(records)
    assert "ab12cd34" not in text
    assert "somebody" not in text
    assert "agent.starting" in text
    assert servable_log(records, max_bytes=len(text) - 1).count("\n") == 1


# --- the guard ---------------------------------------------------------------------------------


class Guarded:
    """A guard on a clock of its own, fed a finished minute at a time."""

    def __init__(self, baseline: float = 30.0) -> None:
        self.clock = FakeClock(100.0)
        self.guard = Guard(baseline, self.clock)
        self.minutes = 0
        assert self.minute(30.0) == ""  # the minute that had ended before the guard began counts for nothing

    def minute(self, rate: float) -> str:
        self.minutes += 1
        capture = LegacyCapture(images_per_s=rate, age_ms_p50=float(self.minutes))
        status = LegacyStatus(state="Enabled", capture=capture)
        reasons = []
        for _ in range(12):
            self.clock.advance(5.0)
            reasons.append(self.guard.legacy(status))
        return next((reason for reason in reasons if reason), "")


def test_one_low_minute_is_borne_and_the_second_in_a_row_ends_the_check():
    guarded = Guarded()
    assert [guarded.minute(rate) for rate in (23.9, 24.0, 23.0)] == ["", "", ""]
    assert "second minute in a row" in guarded.minute(23.0)
    assert guarded.guard.rates == [23.9, 24.0, 23.0, 23.0]


def test_one_very_low_minute_ends_it_at_once():
    assert "17.9 images a second, 60% of its 30.0" in Guarded().minute(17.9)
    assert Guarded().minute(18.0) == ""


def test_a_page_that_is_silent_for_a_minute_ends_it_and_one_answer_begins_anew():
    guarded = Guarded()
    for _ in range(12):
        assert guarded.guard.legacy(None) == ""
        guarded.clock.advance(5.0)
    assert guarded.guard.legacy(FARMING) == ""
    assert guarded.guard.legacy(None) == ""
    guarded.clock.advance(60.0)
    assert "has not answered for 60 s" in guarded.guard.legacy(None)


def test_little_memory_ends_it_after_a_while_and_very_little_at_once():
    guarded = Guarded()
    assert guarded.guard.machine(999) == ""
    guarded.clock.advance(14.0)
    assert guarded.guard.machine(1000) == ""  # enough again
    assert guarded.guard.machine(900) == ""
    guarded.clock.advance(15.0)
    assert "900 MB" in guarded.guard.machine(900)
    assert "499 MB" in Guarded().guard.machine(499)
    assert Guarded().guard.machine(None) == ""


def test_watchers_that_stay_off_end_it_but_not_while_they_load():
    guarded = Guarded()
    fresh = Guard(30.0, guarded.clock)
    assert fresh.agent(("rune",)) == ""
    guarded.clock.advance(89.0)
    assert fresh.agent(("rune",)) == ""
    guarded.clock.advance(1.0)
    assert fresh.agent(("rune",)) == ""
    guarded.clock.advance(30.0)
    assert "cannot look: rune" in fresh.agent(("rune",))
    assert fresh.agent(()) == ""
    assert fresh.agent(None) == ""
    guarded.clock.advance(45.0)
    assert "API has not answered" in fresh.agent(None)


def test_the_quiet_minute_is_the_first_whole_one_of_healthy_farming():
    clock, told = FakeClock(0.0), []
    quiet = QuietMinute(20.0, clock, told.append)

    def look(rate: float, mark: float, state: str = "Enabled") -> float | None:
        clock.advance(5.0)
        return quiet.look(LegacyStatus(state=state, capture=LegacyCapture(images_per_s=rate, age_ms_p50=mark)))

    assert quiet.look(None) is None
    assert look(29.0, 1) is None  # had ended before
    assert look(28.0, 2) is None  # had begun before
    assert look(12.0, 3) is None  # not healthy
    assert look(28.0, 4) is None
    assert look(28.0, 5, "Idle") is None  # not farming: from the beginning
    assert [look(28.0, 6), look(28.1, 7), look(28.1, 7), look(28.2, 8)] == [None, None, None, 28.2]
    assert "the legacy bot is Idle" in told


# --- the figures -------------------------------------------------------------------------------


METRICS = """# HELP maple_bot_turn_p50_ms Time
maple_bot_turn_p50_ms 0.1
maple_bot_turn_p95_ms 0.4
maple_bot_turn_longest_ms 3.0
maple_input_refused_total 0.0
maple_watcher_on{watcher="death"} 1.0
maple_watcher_gap_p50_ms{watcher="death"} 110.0
maple_watcher_gap_p95_ms{watcher="death"} 140.0
maple_watcher_gap_longest_ms{watcher="death"} 200.0
maple_watcher_look_p50_ms{watcher="death"} 0.0
maple_watcher_look_p95_ms{watcher="death"} 0.0
maple_watcher_look_longest_ms{watcher="death"} 0.0
"""


def test_the_agents_figures_are_read_and_an_empty_window_counts_for_nothing():
    record = Record()
    record.add_metrics(parse_metrics(METRICS))
    assert (record.watchers, record.input_refused) == (("death",), 0.0)
    assert record.turns.as_json() == {"p50_ms": 0.1, "p95_ms": 0.4, "p95_ms_worst_window": 0.4, "longest_ms": 3.0}
    assert record.death_gaps.as_json() is not None
    assert record.looks["death"].as_json() is None
    assert (Series().as_json(), rates_json([])) == (None, None)


def test_the_two_positions_are_compared_whatever_the_minimaps_size_is():
    pairs = [(n / 100, n % 7 / 10, 9 + 249 * n / 100, 70 + 145 * (n % 7) / 10) for n in range(MIN_PAIRS + 20)]
    pairs[3] = (*pairs[3][:2], 200.0, 90.0)  # read while the character moved
    found = position_agreement(pairs)
    assert found is not None
    assert found["median_px"] < 0.5
    assert position_agreement(pairs[: MIN_PAIRS - 1]) is None
    assert position_agreement([(0.5, 0.5, 9.0, 70.0)] * MIN_PAIRS) is None


# --- the verdict -------------------------------------------------------------------------------


def good_record() -> Record:
    record = Record(watchers=tuple(WatchersSection.model_fields), input_backends={"none"}, input_refused=0.0)
    record.legacy_states["Enabled"] = 100
    capture = CaptureInfo(backend=CaptureBackendName.WGC, fps=29.0, p95_latency_ms=5.0, window_s=60.0)
    record.agent_windows.append(capture)
    return record


def evidence(lines: list[LegacyLine], sightings: list[AgentSighting], **changes: object) -> Evidence:
    given: dict[str, object] = {
        "complete": True,
        "minutes": 60.0,
        "comparisons": compare(lines, sightings),
        "record": good_record(),
        "legacy_before": [29.0] * 15,
        "legacy_during": [29.0] * 60,
        "told_in_events": True,
        **changes,
    }
    return Evidence(**given)  # type: ignore[arg-type]


def results(judged: tuple[Criterion, ...]) -> dict[str, str]:
    return {criterion.name: criterion.result.value for criterion in judged}


DEATH = "[Revive] Death detected. Attempting to revive."
ALL_LINES = [said(10, CAPTCHA), said(20, RUNE), said(30, DEATH)]
ALL_SEEN = [saw(10), saw(15, What.RUNE), saw(30, What.DEATH)]


def test_an_hour_in_which_everything_happened_and_was_seen_passes():
    judged = judge(evidence(ALL_LINES, ALL_SEEN))
    assert set(results(judged).values()) == {"pass"}
    assert verdict(judged) is Result.PASS


def test_none_of_none_is_not_exercised_and_no_pass():
    judged = judge(evidence([said(20, RUNE)], [saw(15, What.RUNE)]))
    assert {name for name, result in results(judged).items() if result == "not_exercised"} == {
        "lie_detectors",
        "other_sightings",
    }
    assert verdict(judged) is Result.NOT_EXERCISED


def test_a_lie_detector_the_agent_missed_fails_it_and_is_named():
    judged = judge(evidence(ALL_LINES, ALL_SEEN[1:]))
    [missed] = [criterion for criterion in judged if criterion.result is Result.FAIL]
    assert (missed.name, missed.found) == ("lie_detectors", "0 of 1; missed: captcha")
    assert verdict(judged) is Result.FAIL


@pytest.mark.parametrize(
    ("changes", "failed"),
    [
        ({"legacy_during": [27.5] * 60}, "legacy_capture"),
        ({"legacy_during": [22.0] * 4 + [29.0] * 56}, "legacy_capture"),
        ({"legacy_during": [33.0] * 60}, "agent_capture"),
        ({"told_in_events": False}, "events"),
        ({"complete": False}, "length"),
    ],
)
def test_each_criterion_fails_at_its_number(changes: dict[str, object], failed: str):
    assert results(judge(evidence(ALL_LINES, ALL_SEEN, **changes)))[failed] == "fail"


def test_a_watcher_that_was_off_an_input_that_was_tried_and_another_backend_fail():
    record = good_record()
    record.watchers_off = [(NOON, ("rune",)), (after(9), ())]
    record.input_refused = 1.0
    judged = results(judge(evidence(ALL_LINES, ALL_SEEN, record=record)))
    assert (judged["watchers"], judged["no_input"]) == ("fail", "fail")
    record = good_record()
    record.input_backends = {"none", "interception"}
    record.watchers = record.watchers[1:]
    judged = results(judge(evidence(ALL_LINES, ALL_SEEN, record=record)))
    assert (judged["watchers"], judged["no_input"]) == ("fail", "fail")


def test_a_smoke_run_cannot_pass_for_the_hour():
    assert results(judge(evidence(ALL_LINES, ALL_SEEN, minutes=5.0)))["length"] == "not_exercised"
    assert results(judge(evidence(ALL_LINES, ALL_SEEN, minutes=59.98)))["length"] == "pass"  # the hour, clock set


def test_the_summary_is_json_at_every_stage_and_judges_only_at_the_end():
    found = Findings(started_at=NOON, minutes_asked=60.0)
    assert json.loads(json.dumps(summarize(found)))["verdict"] == {"result": None, "criteria": []}
    found.stamp = BuildStamp(version="1.37.0", commit="a5555fb1")
    found.agent_started_at, found.watching_from, found.watched_until = after(0), after(5), after(3605)
    found.lines, found.sightings, found.record = [*ALL_LINES, said(3602, CAPTCHA)], ALL_SEEN, good_record()
    found.legacy_before, found.outcome = [29.0], COMPLETE
    found.record.legacy_status_rates = [29.0]
    told = json.loads(json.dumps(summarize(found)))
    assert told["verdict"]["result"] == "pass"
    assert told["sightings"]["captcha"]["matched"] == 1
    assert told["sightings"]["captcha"]["legacy"] == 1  # the line of the last seconds is left out
    assert (told["minutes_watched"], told["build"]["commit"]) == (60.0, "a5555fb1")
    found.outcome = ABORTED
    assert summarize(found)["verdict"]["failed"] == ["length"]  # type: ignore[index]
    assert found.in_words()[0] == "verdict: FAIL"


def test_the_story_is_in_the_file_at_once_and_an_earlier_result_is_gone(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    (tmp_path / "watch_summary.json").write_text("old", encoding="utf-8")
    story = Story(tmp_path, lambda: NOON)
    assert not (tmp_path / "watch_summary.json").exists()
    story.say("d\u00e9but")
    assert "d\u00e9but" in (tmp_path / "watch_run.log").read_text(encoding="utf-8")
    assert "d?but" in capsys.readouterr().out
    story.serve("watch_summary.json", RUNNING)
    assert (tmp_path / "watch_summary.json").read_text(encoding="utf-8") == RUNNING
    assert not (tmp_path / "watch_summary.json.tmp").exists()
    with pytest.raises(FileNotFoundError):
        Story(tmp_path / "no" / "legacy" / "bot", lambda: NOON)


def test_the_floors_are_the_ones_the_runbook_names():
    floors = Floors()
    assert (floors.low_share, floors.very_low_share, floors.free_mb, floors.free_mb_to_start) == (0.8, 0.6, 1000, 1500)
