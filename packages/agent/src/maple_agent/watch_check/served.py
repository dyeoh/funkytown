"""What may lie where the legacy status page serves it. Anybody who reaches that page reads it, without a password.

It is an allow-list: named fields of named events, and plain short words. Whatever is not named here
stays in the agent's own data folder, where the full logs are.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from types import MappingProxyType
from typing import Any

from ..api.tokens import MIN_TOKEN_LENGTH

MAX_LOG_BYTES = 1024 * 1024
PLAIN = re.compile(r"[A-Za-z0-9 _.:+()-]*")  # no slash of either kind, no quote: no path and no JSON
PRIVATE_WORDS = re.compile(r"bearer|token|password|secret|authorization", re.IGNORECASE)
LONG_RUN = re.compile(rf"[A-Za-z0-9._~+/=-]{{{MIN_TOKEN_LENGTH},}}")  # what could be a token
PATH_LIKE = re.compile(r"[A-Za-z]:[\\/]|\\|/(?:home|users)/", re.IGNORECASE)
BOX = ("left_px", "top_px", "right_px", "bottom_px")
SERVED_EVENTS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "agent.starting": ("api_port", "commit", "deployed", "image_threads", "input_backend", "version", "watch_only"),
        "agent.stopped": ("reason",),
        "agent.stopped_badly": ("api_ended", "bot_ended", "capture_ended", "control_ended", "watchers_ended"),
        "agent.start_failed": (),
        "api.listening": ("port",),
        "api.not_listening": ("port", "retry_s"),
        "bot.loop_started": (),
        "bot.loop_ended": (),
        "bot.state_changed": ("current", "previous", "trigger"),
        "bot.thread_failed": (),
        "bot.turn_failed": ("failed_count",),
        "capture.session_started": ("backend", "failed_start_count", "height_px", "width_px"),
        "capture.session_stalled": ("backend", "idle_s"),
        "capture.source_closed": ("backend",),
        "capture.source_missing": (),
        "capture.start_failed": ("backend",),
        "capture.stats": ("age_p50_ms", "age_p95_ms", "images_per_s", "overrun_count", "unwritten_count"),
        "input.refused": ("kind", "refused_count"),
        "minimap.box_doubtful": BOX,
        "minimap.calibrated": (*BOX, "source"),
        "watch.ended": (),
        "watch.look_failed": ("failed_count", "watcher"),
        "watch.model_missing": ("model",),
        "watch.nobody_looks": (),
        "watch.pass_failed": ("failed_count",),
        "watch.seen": (
            *("answered_ms", "frame_seq", "number", "score", "seen_at", "text_score", "tilt_deg", "watcher", "what"),
            *BOX,
        ),
        "watch.sighting_ended": ("frame_seq", "lasted_s", "look_count", "number", "watcher", "what"),
        "watch.sightings_dropped": ("dropped_count", "watcher"),
        "watch.started": (),
        "watch.thread_failed": (),
        "watch.watcher_back": ("failed_count", "watcher"),
        "watch.watcher_failed_to_load": ("watcher",),
        "watch.watcher_off": ("watcher",),
    }
)


def plain(value: object) -> bool:
    """True for a number, a truth value or None, and for a text too short and too plain to be a token or a path."""
    if value is None or isinstance(value, (bool, int, float)):
        return True
    if not isinstance(value, str) or len(value) >= MIN_TOKEN_LENGTH:
        return False
    return PLAIN.fullmatch(value) is not None and PRIVATE_WORDS.search(value) is None


def plain_word(text: str) -> str:
    """``text`` when it is plain, else a word in its place."""
    return text if plain(text) else "(not shown)"


def clean_line(text: str, otherwise: str) -> str:
    """A line of the legacy log, or ``otherwise`` when something in it looks like a token or a path."""
    private = any(pattern.search(text) for pattern in (PRIVATE_WORDS, LONG_RUN, PATH_LIKE))
    return otherwise if private else text


def served_record(record: Mapping[str, Any]) -> dict[str, Any] | None:
    """The part of one record that may be shown; None for an event that is not named above."""
    event = record.get("event")
    fields = SERVED_EVENTS.get(event) if isinstance(event, str) else None
    if fields is None:
        return None
    return {name: record[name] for name in ("timestamp", "level", "event", *fields) if plain(record.get(name, {}))}


def served_log(records: Iterable[Mapping[str, Any]], full_log: str, max_bytes: int = MAX_LOG_BYTES) -> str:
    """The newest records, at most ``max_bytes`` of them, after a line that says what is left out and where it is."""
    shown = [served_record(record) for record in records]
    lines = [json.dumps(record).encode() for record in shown if record is not None]
    left_out = len(shown) - len(lines)
    kept: list[bytes] = []
    size = 0
    for line in reversed(lines):
        size += len(line) + 1
        if size > max_bytes:
            break
        kept.append(line)
    head = {"event": "check.about", "left_out": left_out, "too_old": len(lines) - len(kept), "full_log": full_log}
    return b"".join(line + b"\n" for line in (json.dumps(head).encode(), *reversed(kept))).decode()
