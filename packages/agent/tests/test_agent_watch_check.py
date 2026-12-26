"""The parts of the watch-only check on made logs and figures: the comparison, the guard, the verdict."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from legacy_standin import capture_line, log_line
from maple_agent.folders import installation
from maple_agent.settings import WatchersSection
from maple_agent.watch import What
from maple_agent.watch_check import Comparison, Floors, Guard, compare
from maple_agent.watch_check.agent_page import EventParser, parse_metrics, sighting_of
from maple_agent.watch_check.compare import rules, wanted
from maple_agent.watch_check.criteria import Criterion, Evidence, Result, judge, verdict
from maple_agent.watch_check.legacy import (
    LegacyCapture,
    LegacyLine,
    LegacyLogs,
    LegacyStatus,
    LogBook,
    capture_rates,
    dated,
)
from maple_agent.watch_check.quiet import QuietMinutes
from maple_agent.watch_check.record import MIN_PAIRS, Record, Series, position_agreement, rates_json
from maple_agent.watch_check.served import served_log
from maple_agent.watch_check.sightings import AgentLog, AgentSighting, together, whole_ms
from maple_agent.watch_check.story import Story
from maple_agent.watch_check.summary import ABORTED, COMPLETE, RUNNING, Findings, summarize
from maple_contracts.api.v1 import (
    CaptureBackendName,
    CaptureInfo,
    EventEnvelope,
    LieDetectorDetected,
    MachineMemory,
    MemoryResponse,
    ProcessMemory,
)
from maple_contracts.common import BuildStamp
from maple_core.timing import FakeClock

NOON = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
FARMING = LegacyStatus(state="Enabled", capture=LegacyCapture(images_per_s=29.0))


def after(seconds: float) -> datetime:
    return NOON + timedelta(seconds=seconds)


def said(seconds: float, text: str) -> LegacyLine:
    return LegacyLine(after(seconds), text)


def saw(seconds: float, what: What = What.CAPTCHA, seq: int = 7, lasted_s: float = 0.0) -> AgentSighting:
    return AgentSighting(what.value, after(seconds), after(seconds + lasted_s), seq, 0.91, in_events=True)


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


def test_as_many_pairs_as_can_be_and_of_those_the_nearest():
    lost = "[Notifier] Login screen detected: the server disconnected. Logging in again..."
    kind = kind_of(
        "lost_connection", [said(200, lost)], [saw(80, What.LOGIN_SCREEN, 1), saw(198, What.LOGIN_SCREEN, 2)]
    )
    assert [pair.agent.frame_seq for pair in kind.matched] == [2]  # not the false one two minutes earlier
    assert [sighting.frame_seq for sighting in kind.only_agent] == [1]
    lines = [said(0, CAPTCHA), said(6, CAPTCHA)]
    kind = kind_of("captcha", lines, [saw(4, seq=1), saw(10, seq=2)])  # the nearest pair alone would leave one line out
    assert [pair.agent.frame_seq for pair in kind.matched] == [1, 2]


RUNE_SLACK_S = 65.0  # the watcher's minute, and a little


@pytest.mark.parametrize(
    ("walked_after", "matched"),
    [(-6.0, 0), (-5.0, 1), (0.0, 1), (300.0, 1), (300.0 + RUNE_SLACK_S, 1), (300.5 + RUNE_SLACK_S, 0)],
)
def test_a_rune_is_matched_for_as_long_as_the_agent_saw_it(walked_after: float, matched: int):
    kind = kind_of("rune", [said(1000 + walked_after, RUNE)], [saw(1000, What.RUNE, lasted_s=300.0)])
    assert len(kind.matched) == matched


def test_of_two_runes_the_one_the_agent_missed_is_told():
    lines = [said(100, RUNE), said(400, RUNE)]
    kind = kind_of("rune", lines, [saw(20, What.RUNE, 2, lasted_s=70.0)])  # gone at 90, solved
    assert (len(kind.matched), [line.at for line in kind.only_legacy]) == (1, [after(400)])


def test_two_tries_at_one_rune_share_its_sighting_and_the_newest_counts():
    lines = [said(100, RUNE), said(190, RUNE)]
    kind = kind_of("rune", lines, [saw(20, What.RUNE, 2, lasted_s=180.0)])
    assert (kind.legacy_count, kind.agent_count, len(kind.matched)) == (2, 1, 2)
    kind = kind_of("rune", lines[:1], [saw(20, What.RUNE, 2, lasted_s=30.0), saw(90, What.RUNE, 9, lasted_s=5.0)])
    assert [pair.agent.frame_seq for pair in kind.matched] == [9]
    assert [sighting.frame_seq for sighting in kind.only_agent] == [2]


def test_every_line_of_the_readmes_table_has_its_rule_and_every_sight_a_kind():
    assert {what for rule in rules() for what in rule.whats} == set(What)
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
        assert wanted(text)
    assert not wanted("[Bot] nothing of note")
    assert kind_of("captcha", [said(1, "[LieDetector] False alarm (gone before a reading)")], []).legacy_count == 0


def test_an_hour_with_nothing_in_it_compares_to_nothing():
    kinds = compare([said(1, "[Bot] farming")], [])
    assert all((kind.legacy_count, kind.agent_count) == (0, 0) for kind in kinds)


# --- the logs ----------------------------------------------------------------------------------


def test_a_logs_times_get_their_dates_over_midnight():
    now = datetime(2026, 12, 27, 0, 1, tzinfo=UTC)
    lines = [
        "[23:59:58.500] one",
        "no time",
        "[25:61:00.000] no such time",
        "[00:00:30.000] two",
        "[00:00:29.990] three",
        "[00:01:02.000] four",
    ]
    made = dated(lines, now)
    assert [line.text for line in made] == ["one", "two", "three", "four"]
    assert made[0].at == datetime(2026, 12, 26, 23, 59, 58, 500_000, tzinfo=UTC)
    assert {line.at.day for line in made[1:]} == {27}


def test_the_capture_rate_is_read_from_the_log_with_and_without_colours():
    plain = capture_line(NOON, 29.3)
    coloured = plain.replace("images_per_s=29.3", "\x1b[36mimages_per_s\x1b[0m=\x1b[35m29.3\x1b[0m")
    lines = dated([plain, coloured, log_line(NOON, "images_per_s=1.0")], NOON)
    assert [rate for _, rate in capture_rates(lines)] == [29.3, 29.3]


def page(*texts: str, before: int = 0) -> LegacyLogs:
    """The log's last lines, a second apart, after ``before`` others that the page left out."""
    lines = tuple(log_line(after(number), text) for number, text in enumerate(texts))
    return LegacyLogs(lines=lines, total=before + len(lines))


def test_a_log_that_is_read_again_gives_each_line_once_and_counts_what_was_lost():
    book = LogBook(lambda text: text.startswith("k"), lambda: after(60))
    book.add(page("k0", "x", "k2"))
    book.add(page("k0", "x", "k2", "k3"))
    assert ([line.text for line in book.lines], book.lost, book.restarts) == (["k0", "k2", "k3"], 0, [])
    book.add(page("k0", "x", "k2", "k3", "k4", before=10))  # 15 lines now, 4 before: 6 were never shown
    assert ([line.text for line in book.lines], book.lost) == (["k0", "k2", "k3", "k4"], 6)


@pytest.mark.parametrize("again", [("k9",), ("y", "z", "k9", "w"), ("y", "z", "w", "v", "k9")])
def test_a_log_that_began_anew_is_a_restart_whether_it_is_shorter_or_longer(again: tuple[str, ...]):
    times = iter([after(60), after(660)])
    book = LogBook(lambda text: text.startswith("k"), lambda: next(times))
    book.add(page("k0", "x", "k2"))
    book.add(page(*again))
    assert [line.text for line in book.lines] == ["k0", "k2", "k9"]
    [restart] = book.restarts
    assert (restart.read_last_at, restart.noticed_at) == (after(60), after(660))


def agent_log(folder: Path, *records: dict[str, object]) -> Path:
    file = folder / "agent.log"
    file.write_text("".join(json.dumps(record) + "\n" for record in records) + '{"event": "cut sh', encoding="utf-8")
    return file


def seen_line(what: str, seconds: float, number: int = 1, **more: object) -> dict[str, object]:
    line = {"event": "watch.seen", "timestamp": after(seconds + 1).isoformat(), "watcher": what, "what": what}
    return {**line, "number": number, "frame_seq": 5, "score": 0.9, "seen_at": after(seconds).isoformat(), **more}


def read_log(folder: Path, *records: dict[str, object]) -> AgentLog:
    log = AgentLog(agent_log(folder, *records), NOON)
    log.read()
    return log


def test_events_and_log_lines_of_one_sighting_are_one(tmp_path: Path):
    seen_at = after(1.2345678)
    event = LieDetectorDetected(ts=seen_at, variant="captcha", frame_seq=5, score=0.9)
    from_event = sighting_of(EventEnvelope(seq=1, stream_id="s", event=event))
    assert from_event is not None
    line = seen_line("captcha", 0, seen_at=seen_at.isoformat(timespec="milliseconds"))
    old = seen_line("captcha", -50)
    [captcha, only_logged] = together(
        [from_event], read_log(tmp_path, old, line, seen_line("rune", 9)).sightings(after(99))
    )
    assert (captcha.at, captcha.in_events, captcha.in_log) == (whole_ms(seen_at), True, True)
    assert (only_logged.what, only_logged.in_events, only_logged.in_log) == ("rune", False, True)


def test_a_sighting_lasts_until_the_log_says_it_ended_or_to_the_checks_end(tmp_path: Path):
    ended = {"event": "watch.sighting_ended", "timestamp": after(90).isoformat(), "watcher": "rune", "number": 1}
    log = read_log(tmp_path, seen_line("rune", 10), {**ended, "lasted_s": 20.5}, seen_line("rune", 100, number=2))
    assert [one.until for one in log.sightings(after(3600))] == [after(30.5), after(3600)]
    still_there = kind_of("rune", [said(3000, RUNE)], log.sightings(after(3600)))
    assert (len(still_there.matched), len(still_there.only_agent)) == (1, 1)


def test_older_log_files_are_read_and_a_damaged_record_costs_itself_only(tmp_path: Path):
    for number, seconds in ((2, 1), (1, 2)):
        agent_log(tmp_path, seen_line("rune", seconds, number)).rename(tmp_path / f"agent.log.{number}")
    bad = [seen_line("rune", 3, seen_at="yesterday"), seen_line("rune", 4, seen_at="2026-12-27T12:00:00")]
    log = read_log(tmp_path, *bad, {"event": "watch.seen"}, seen_line("rune", 5, score="NaN", frame_seq="x"))
    assert [(one.at, one.score) for one in log.sightings(after(99))] == [
        (after(1), 0.9),
        (after(2), 0.9),
        (after(5), None),
    ]
    assert log.damaged == 6  # three lines that are cut short, one without a time, two with none that can be read


# --- what is served without a password ---------------------------------------------------------


TOKENS = ("tok_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", "bEaReR abc123", "C:\\Users\\Somebody", "s3cr3t-inside")


def nasty(field: str) -> list[dict[str, object]]:
    """The same allowed event with each private thing in an allowed field, and with others that are not allowed."""
    base = {"event": "agent.stopped", "timestamp": after(1).isoformat(), "level": "info"}
    texts: list[object] = [*TOKENS[:3], {"nested": TOKENS[3]}, [TOKENS[3]], "/home/somebody/x"]
    return [{**base, field: text} for text in texts]


def test_the_served_log_has_named_fields_of_named_events_and_nothing_private():
    records = [
        *nasty("reason"),
        *nasty("exception"),
        {"event": "somebody.elses", "timestamp": after(1).isoformat(), "level": "info", "text": "hello"},
        {"event": {"a": 1}, "timestamp": after(1).isoformat()},
        {"event": "agent.stopped", "timestamp": after(2).isoformat(), "level": "info", "reason": "command"},
        seen_line("rune", 3, text="a name", left_px=4),
    ]
    text = served_log(records, "elsewhere")
    lowered = text.lower()
    assert not [
        word for word in (*TOKENS, "somebody", "hello", "a name", "exception", "nested") if word.lower() in lowered
    ]
    lines = [json.loads(line) for line in text.splitlines()]
    assert (lines[0]["left_out"], lines[0]["full_log"]) == (2, "elsewhere")
    assert lines[-2]["reason"] == "command"
    assert (lines[-1]["what"], lines[-1]["left_px"], lines[-1]["score"]) == ("rune", 4, 0.9)


def test_the_served_log_keeps_the_newest_bytes():
    records = [{"event": "watch.ended", "timestamp": after(n).isoformat(), "level": "info"} for n in range(100)]
    whole = served_log(records, "x").encode()
    line = len(whole.splitlines()[-1]) + 1
    cut = [json.loads(one) for one in served_log(records, "x", max_bytes=line * 10 + line // 2).splitlines()]
    assert (cut[0]["too_old"], len(cut)) == (90, 11)
    assert cut[-1]["timestamp"] == after(99).isoformat()


@pytest.mark.parametrize("private", TOKENS[:3])
def test_the_summary_shows_nothing_private_whoever_wrote_it(private: str):
    found = Findings(started_at=NOON, minutes_asked=60.0, outcome=ABORTED)
    found.agent_started_at, found.watching_from, found.watched_until = after(0), after(5), after(3605)
    found.lines = [said(100, f'[ServerMonitor] Client error dialog: "{private}"'), said(101, f"{CAPTCHA} {private}")]
    found.sightings = [AgentSighting(private, after(9), after(9))]
    found.record.add_legacy(LegacyStatus(state=private))
    memory = MachineMemory(total_mb=9, free_mb=5, used_percent=5, commit_mb=5, commit_limit_mb=9)
    program = ProcessMemory(name=private, processes=1, working_set_mb=1, private_mb=1)
    found.record.add_machine(MemoryResponse(memory=memory, processes=[program]))
    found.record.note_programs_before(MemoryResponse(memory=memory, processes=[program]))
    text = json.dumps(summarize(found, "elsewhere"))
    assert json.dumps(private)[1:-1].lower() not in text.lower()
    assert "[ServerMonitor] Client error dialog" in text


# --- the guard ---------------------------------------------------------------------------------


class Guarded:
    """A guard on a clock of its own, fed a finished minute at a time."""

    def __init__(self, baseline: float = 30.0) -> None:
        self.clock = FakeClock(100.0)
        self.guard = Guard(baseline, self.clock)
        self.status = FARMING
        self.minutes = 0
        assert self.minute(30.0) == ""  # the minute that had ended before the guard began counts for nothing

    def minute(self, rate: float) -> str:
        self.minutes += 1
        capture = LegacyCapture(images_per_s=rate, age_ms_p50=float(self.minutes))
        self.status = LegacyStatus(state="Enabled", capture=capture)
        return self.go_on(60.0)

    def go_on(self, seconds: float) -> str:
        """The same figures for so long; the first reason to stop."""
        for _ in range(int(seconds / 5.0)):
            self.clock.advance(5.0)
            reason = self.guard.legacy(self.status)
            if reason:
                return reason
        return ""


def test_one_low_minute_is_borne_and_the_second_in_a_row_ends_the_check():
    guarded = Guarded()
    assert [guarded.minute(rate) for rate in (23.9, 24.0, 23.0)] == ["", "", ""]
    assert "second minute in a row" in guarded.minute(23.0)
    assert guarded.guard.rates == [23.9, 24.0, 23.0, 23.0]


def test_one_very_low_minute_ends_it_at_once():
    assert "17.9 images a second, 60% of its 30.0, while it was Enabled" in Guarded().minute(17.9)
    assert Guarded().minute(18.0) == ""


def test_a_low_minute_whose_figures_stay_is_no_second_one_and_after_three_minutes_the_guest_leaves():
    guarded = Guarded()
    assert guarded.minute(22.0) == ""
    assert guarded.go_on(115.0) == ""
    assert guarded.guard.rates == [22.0]
    assert "(Enabled) has not reported its capture for 180 s" in guarded.go_on(30.0)
    assert guarded.guard.rates == [22.0]


def test_there_is_no_guard_without_a_baseline():
    with pytest.raises(ValueError, match="baseline"):
        Guard(0.0, FakeClock())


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


def test_a_silence_of_the_agent_is_no_time_in_which_a_watcher_was_off():
    clock = FakeClock(0.0)
    guard = Guard(30.0, clock)
    clock.advance(100.0)
    assert guard.agent(("rune",)) == ""
    for _ in range(8):
        clock.advance(5.0)
        assert guard.agent(None) == ""
    assert guard.agent(("rune",)) == ""  # 40 s later, of which nobody knows
    clock.advance(30.0)
    assert "cannot look: rune" in guard.agent(("rune",))


def test_the_baseline_is_the_lower_of_two_healthy_minutes_that_differ():
    clock, told = FakeClock(0.0), []
    quiet = QuietMinutes(20.0, clock, told.append)

    def look(rate: float, mark: float, state: str = "Enabled") -> float | None:
        clock.advance(5.0)
        return quiet.look(LegacyStatus(state=state, capture=LegacyCapture(images_per_s=rate, age_ms_p50=mark)))

    assert look(29.0, 1) is None  # had ended before
    assert look(28.0, 2) is None  # one minute seen to end
    clock.advance(600.0)
    assert look(28.0, 2) is None  # the same one, however long it stays
    assert quiet.look(None) is None  # a look without an answer costs nothing else
    assert look(29.5, 3) == 28.0
    assert "the legacy bot is not answering" in told


def test_an_unhealthy_minute_or_another_state_begins_the_baseline_anew():
    quiet = QuietMinutes(20.0, FakeClock(0.0), lambda _text: None)

    def look(rate: float, mark: float, state: str = "Enabled") -> float | None:
        return quiet.look(LegacyStatus(state=state, capture=LegacyCapture(images_per_s=rate, age_ms_p50=mark)))

    assert [look(29.0, 1), look(28.0, 2), look(12.0, 3), look(28.0, 4)] == [None] * 4
    assert look(28.0, 5, "Idle") is None
    assert [look(28.0, 6), look(28.1, 7), look(28.1, 7), look(28.2, 8)] == [None, None, None, 28.1]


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
    assert (record.watchers, record.input_refused) == ({"death"}, 0.0)
    assert record.turns.as_json() == {
        "windows": 1,
        "p50_ms": 0.1,
        "p95_ms": 0.4,
        "p95_ms_worst_window": 0.4,
        "longest_ms": 3.0,
    }
    assert record.death_gaps.as_json() is not None
    assert record.looks["death"].as_json() is None
    assert (Series().as_json(), rates_json([])) == (None, None)


def test_what_was_bad_once_stays_bad():
    record = Record()
    record.add_metrics(parse_metrics(METRICS.replace("maple_input_refused_total 0.0", "maple_input_refused_total 2.0")))
    record.add_metrics(parse_metrics(METRICS))
    record.add_metrics(parse_metrics(""))
    assert (record.watchers, record.input_refused) == ({"death"}, 2.0)


def test_a_figure_that_is_no_number_costs_itself_only():
    metrics = parse_metrics(
        'maple_a 1.5\nmaple_b NaN\nmaple_c x\nmaple_d{watcher="lost-game"} 2\nmaple_e +Inf\n# HELP x y\n'
    )
    assert (metrics.get("a"), metrics.get("b"), metrics.get("d", "lost-game"), metrics.refused) == (1.5, None, 2.0, 3)


@pytest.mark.parametrize("end", [b"\n", b"\r\n"])
def test_events_are_read_whatever_ends_their_lines(end: bytes):
    event = LieDetectorDetected(ts=NOON, variant="captcha", frame_seq=5, score=0.9)
    data = EventEnvelope(seq=7, stream_id="s", event=event).model_dump_json().encode()
    parser = EventParser()

    def feed(*lines: bytes) -> list[str]:
        found = [parser.feed(line + end) for line in lines]
        return [one.what for one in found if one is not None]

    assert feed(b"id: 7", b"event: lie_detector_detected", b"data: " + data, b"") == ["captcha"]
    assert feed(b"data: " + data, b"") == []  # an event without a kind has not that of the one before
    assert feed(b": nothing new", b"", b"id: seven", b"event: alert", b"data: {", b"") == []
    assert parser.damaged == 2
    assert feed(b"id: 10", b"event:lie_detector_detected", b"data:" + data, b"") == ["captcha"]
    assert parser.lost == 2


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
    record = Record(watchers=set(WatchersSection.model_fields), input_backends={"none"}, input_refused=0.0)
    record.legacy_states["Enabled"] = 100
    capture = CaptureInfo(backend=CaptureBackendName.WGC, fps=29.0, p95_latency_ms=5.0, window_s=60.0)
    record.agent_windows.extend([capture] * 60)
    return record


def evidence(lines: list[LegacyLine], sightings: list[AgentSighting], **changes: object) -> Evidence:
    given: dict[str, object] = {
        "complete": True,
        "minutes": 60.0,
        "comparisons": compare(lines, sightings),
        "record": good_record(),
        "legacy_before": [29.0] * 15,
        "legacy_during": [29.0] * 60,
        "told": [True] * len(sightings),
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
    nothing = results(judge(evidence([], [])))
    assert {nothing[name] for name in ("runes", "lie_detectors", "other_sightings", "events")} == {"not_exercised"}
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
        ({"told": [True, False]}, "events"),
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
    record.watchers.remove("rune")
    judged = results(judge(evidence(ALL_LINES, ALL_SEEN, record=record)))
    assert (judged["watchers"], judged["no_input"]) == ("fail", "fail")


def test_a_smoke_run_cannot_pass_for_the_hour():
    assert results(judge(evidence(ALL_LINES, ALL_SEEN, minutes=5.0)))["length"] == "not_exercised"
    assert results(judge(evidence(ALL_LINES, ALL_SEEN, minutes=59.5)))["length"] == "not_exercised"
    assert results(judge(evidence(ALL_LINES, ALL_SEEN, minutes=60.0)))["length"] == "pass"


def test_a_rate_that_rests_on_a_few_minutes_judges_nothing():
    judged = judge(evidence(ALL_LINES, ALL_SEEN, legacy_during=[11.0] * 5))
    assert {results(judged)[name] for name in ("agent_capture", "legacy_capture")} == {"not_exercised"}
    assert "5 finished minutes" in next(one.found for one in judged if one.name == "legacy_capture")


def test_a_frame_of_exactly_the_limit_is_too_old():
    record = good_record()
    record.agent_windows = [window.model_copy(update={"p95_latency_ms": 100.0}) for window in record.agent_windows]
    assert results(judge(evidence(ALL_LINES, ALL_SEEN, record=record)))["agent_capture"] == "fail"


def test_the_summary_is_json_at_every_stage_and_judges_only_at_the_end():
    found = Findings(started_at=NOON, minutes_asked=60.0)
    assert json.loads(json.dumps(summarize(found, "elsewhere")))["verdict"] == {"result": None, "criteria": []}
    found.stamp = BuildStamp(version="1.37.0", commit="a5555fb1")
    found.agent_started_at, found.watching_from, found.watched_until = after(0), after(5), after(3605)
    found.lines, found.sightings, found.record = [*ALL_LINES, said(3602, CAPTCHA)], ALL_SEEN, good_record()
    found.legacy_before, found.outcome = [29.0], COMPLETE
    found.record.legacy_status_rates, found.watched_s = [29.0] * 60, 3600.0
    told = json.loads(json.dumps(summarize(found, "elsewhere")))
    assert told["verdict"]["result"] == "pass"
    assert told["sightings"]["captcha"]["matched"] == 1
    assert told["sightings"]["captcha"]["legacy"] == 1  # the line of the last seconds is left out
    assert (told["minutes_watched"], told["build"]["commit"]) == (60.0, "a5555fb1")
    found.outcome = ABORTED
    assert summarize(found, "elsewhere")["verdict"]["failed"] == ["length"]  # type: ignore[index]
    assert found.in_words()[0] == "verdict: FAIL"


def test_the_story_is_in_the_files_at_once_and_an_earlier_result_is_gone(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    served, private = tmp_path / "out", tmp_path / "data" / "logs"
    served.mkdir()
    (served / "watch_summary.json").write_text("old", encoding="utf-8")
    story = Story(served, private, lambda: NOON)
    assert not (served / "watch_summary.json").exists()
    story.say("d\u00e9but")
    story.show("a path")
    story.note("a traceback")
    assert (served / "watch_run.log").read_text(encoding="utf-8").splitlines()[0].endswith("d\u00e9but")
    assert len((served / "watch_run.log").read_text(encoding="utf-8").splitlines()) == 1
    assert "d?but" in capsys.readouterr().out
    full = (private / "watch_check.log").read_text(encoding="utf-8")
    assert [text in full for text in ("d\u00e9but", "a path", "a traceback")] == [True] * 3
    story.serve("watch_summary.json", RUNNING)
    assert (served / "watch_summary.json").read_text(encoding="utf-8") == RUNNING
    with pytest.raises(FileNotFoundError):
        Story(tmp_path / "no" / "legacy" / "bot", private, lambda: NOON)


def test_a_file_that_is_in_use_costs_the_line_and_leaves_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    story = Story(tmp_path / "out", tmp_path / "data", lambda: NOON, FakeClock())

    def in_use(_self: Path, _target: Path) -> Path:
        raise PermissionError(13, "in use")

    monkeypatch.setattr(Path, "replace", in_use)
    story.serve("watch_summary.json", "{}")
    assert [path.name for path in (tmp_path / "out").iterdir()] == []
    assert "it is in use" in story.full_log.read_text(encoding="utf-8")


def test_the_runbook_names_the_guards_real_numbers():
    floors = Floors()
    text = (installation() / "docs" / "runbooks" / "agent-watch-only.md").read_text(encoding="utf-8")
    for words in (
        f"{floors.low_share:.0%} of the baseline for two minutes in a row",
        f"under {floors.very_low_share:.0%} for one",
        f"Less than {floors.free_mb_to_start} MB before the start",
        f"Under {floors.free_mb} MB for {floors.free_for_s:.0f} s, or under {floors.free_mb_at_once} MB",
        f"the same figures for {floors.unreported_s / 60:.0f} minutes",
    ):
        assert words in text, words
