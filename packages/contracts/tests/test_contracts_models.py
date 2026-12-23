"""Contract models: validation rules and wire round-trips."""

from datetime import UTC, datetime

import pytest
from maple_contracts.api.v1 import (
    ActionRequest,
    Alert,
    AlertSeverity,
    BotState,
    Event,
    EventEnvelope,
    StateChanged,
)
from maple_contracts.assets import AssetEntry, AssetManifest
from maple_contracts.common import ClientBox
from maple_contracts.solver.v1 import LieDetectorVariant, ViolettaResult
from pydantic import TypeAdapter, ValidationError

NOW = datetime(2026, 11, 27, tzinfo=UTC)


def test_client_box_rejects_empty_and_reports_centre():
    box = ClientBox(x1=10, y1=20, x2=30, y2=60)
    assert (box.width, box.height) == (20, 40)
    assert (box.centre.x, box.centre.y) == (20, 40)
    with pytest.raises(ValidationError):
        ClientBox(x1=5, y1=5, x2=5, y2=10)


def test_contracts_are_frozen_and_reject_unknown_fields():
    box = ClientBox(x1=0, y1=0, x2=1, y2=1)
    with pytest.raises(ValidationError):
        box.x1 = 3  # type: ignore[misc]
    with pytest.raises(ValidationError):
        ClientBox(x1=0, y1=0, x2=1, y2=1, z=2)  # type: ignore[call-arg]


def test_events_discriminate_on_type_and_round_trip():
    adapter: TypeAdapter[Event] = TypeAdapter(Event)
    changed = StateChanged(ts=NOW, previous=BotState.ENABLED, current=BotState.LIE_DETECTOR, trigger="ld")
    alert = Alert(ts=NOW, severity=AlertSeverity.CRITICAL, code="ld_failed", message="siren")
    for event in (changed, alert):
        assert adapter.validate_json(adapter.dump_json(event)) == event
    envelope = EventEnvelope(stream_id="s", seq=7, event=alert)
    assert EventEnvelope.model_validate_json(envelope.model_dump_json()) == envelope


def test_bot_state_wire_names_are_stable():
    # wire names are part of the v1 contract; renaming one is a breaking change
    assert BotState.LIE_DETECTOR.value == "lie_detector"
    assert BotState("enabled") is BotState.ENABLED
    assert len(BotState) == 17  # with UNKNOWN, what an older reader makes of a newer state


def test_action_timeout_bounds():
    assert ActionRequest(name="x").timeout_s == 120.0
    with pytest.raises(ValidationError):
        ActionRequest(name="x", timeout_s=0)


def test_violetta_slots_bounded():
    ViolettaResult(model_id="m", model_version="1", latency_ms=1.0, slots=[0, 3, 1], confidence=0.9)
    with pytest.raises(ValidationError):
        ViolettaResult(model_id="m", model_version="1", latency_ms=1.0, slots=[4], confidence=0.9)
    assert LieDetectorVariant("clicker") is LieDetectorVariant.CLICKER


def test_asset_manifest_rejects_duplicate_ids_and_bad_hashes():
    entry = AssetEntry(id="ui.x", wz_path="UI/a.img/b", file="ui/x.png", sha256="0" * 64, width=4, height=4)
    manifest = AssetManifest(extracted_at=NOW, entries=[entry])
    assert manifest.by_id()["ui.x"] is entry
    with pytest.raises(ValueError, match="duplicate"):
        AssetManifest(extracted_at=NOW, entries=[entry, entry]).by_id()
    with pytest.raises(ValidationError):
        AssetEntry(id="ui.y", wz_path="p", file="f", sha256="xyz", width=1, height=1)
