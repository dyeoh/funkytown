"""configure_logging wires console, rotating JSON file and the /v1/logs ring buffer."""

import json
import logging
from pathlib import Path

import pytest
from maple_core.logging import configure_logging, get_logger


@pytest.fixture
def restore_root_logging():
    root = logging.getLogger()
    saved = (list(root.handlers), root.level)
    yield
    root.handlers[:] = saved[0]
    root.setLevel(saved[1])


@pytest.mark.usefixtures("restore_root_logging")
def test_structlog_event_reaches_json_file_and_ring(tmp_path: Path):
    log_file = tmp_path / "logs" / "agent.jsonl"
    ring = configure_logging("INFO", log_file=log_file)
    get_logger("maple.test").info("capture_probed", backend="wgc", fps=60)
    get_logger("maple.test").debug("hidden_below_level")
    for handler in logging.getLogger().handlers:
        handler.flush()

    records = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
    probed = [r for r in records if r.get("event") == "capture_probed"]
    assert len(probed) == 1
    assert probed[0]["backend"] == "wgc"
    assert probed[0]["level"] == "info"
    assert not [r for r in records if r.get("event") == "hidden_below_level"]
    assert any(r["logger"] == "maple.test" for r in ring.tail(50))


@pytest.mark.usefixtures("restore_root_logging")
def test_ring_keeps_a_structured_call_as_its_event_name_and_fields():
    # the ring serves /v1/logs: an event dict flattened into one string cannot be filtered or shown
    ring = configure_logging("INFO")
    get_logger("maple.test").info("capture.session_restarted", reason="window_recreated", age_ms=12.5)
    logging.getLogger("third.party").warning("plain %s", "message", extra={"elapsed_ms": 3})

    ours, theirs = ring.tail(2)
    assert ours["event"] == "capture.session_restarted"
    assert ours["fields"] == {"reason": "window_recreated", "age_ms": 12.5}
    assert theirs["event"] == "plain message"
    assert theirs["fields"] == {"elapsed_ms": 3}


@pytest.mark.usefixtures("restore_root_logging")
def test_ring_fields_are_values_json_can_carry(tmp_path: Path):
    ring = configure_logging("INFO")
    get_logger("maple.test").info("recorder.folder_closed", folder=tmp_path, frames=12, error=ValueError("bad"))

    fields = ring.tail(1)[0]["fields"]
    assert fields == {"folder": str(tmp_path), "frames": 12, "error": "bad"}
    json.dumps(fields)
