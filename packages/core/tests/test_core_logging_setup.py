"""configure_logging wires console, rotating JSON file and the /v1/logs ring buffer."""

import json
import logging
from pathlib import Path

import pytest
from maple_core.logging import RING, configure_logging, get_logger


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
    configure_logging("INFO", log_file=log_file)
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
    assert any(r["logger"] == "maple.test" for r in RING.tail(50))
