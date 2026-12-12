"""Room of Truth: the dark jail map with the "Time Remaining" board stops the bot once."""

import importlib
from pathlib import Path

import cv2
import numpy as np

from src.detection import room_of_truth as rot

FIX = Path(__file__).parent / 'fixtures' / 'lie_detector'


def _jail():
    frame = np.full((768, 1366, 3), 8, np.uint8)            # the dark map
    crop = cv2.imread(str(FIX / 'room_of_truth.jpg'))        # Maple 2026-11-30, cut at (380, 80)
    frame[80:80 + crop.shape[0], 380:380 + crop.shape[1]] = crop
    return frame


def _farming():
    wall = cv2.imread(str(FIX / 'damage_wall.jpg'))
    frame = np.random.default_rng(0).integers(40, 200, (768, 1366, 3), dtype=np.uint8)
    frame[:wall.shape[0], :wall.shape[1]] = wall[:768, :1366]
    return frame


def test_jail_is_recognised_and_farming_is_not():
    assert rot.in_room_of_truth(_jail())
    assert not rot.in_room_of_truth(_farming())


def test_the_board_on_a_bright_map_is_not_the_jail():
    frame = _farming()
    jail = _jail()
    frame[100:220, 560:840] = jail[100:220, 560:840]          # a "Time Remaining" timer elsewhere
    assert rot.label_score(frame) >= rot.LABEL_THRESHOLD and not rot.in_room_of_truth(frame)


def test_fires_once_after_confirm_checks_and_again_only_after_leaving():
    det = rot.RoomOfTruthDetector(confirm=3, gone=2)
    jail, out = _jail(), _farming()
    seen = [det.update(f) for f in (jail, jail, jail, jail, out, jail, out, out, jail, jail, jail)]
    assert seen == [False, False, True, False, False, False, False, False, False, False, True]


def test_jail_stops_the_bot_and_alerts(monkeypatch):
    nm = importlib.import_module('src.modules.notifier')
    fake = nm.Notifier.__new__(nm.Notifier)
    fake._jail_checked_at = 0.0
    fake._jail_detector = rot.RoomOfTruthDetector(confirm=1)
    calls = []
    monkeypatch.setattr(nm.config.state_manager, 'set_state', lambda s: calls.append(s.value))
    monkeypatch.setattr(nm, 'release_all_keys', lambda: calls.append('release'))
    monkeypatch.setattr(nm.debug_shots, 'save', lambda *a, **k: calls.append('saved'))
    monkeypatch.setattr(nm, '_freeze_evidence', lambda reason: calls.append(reason))
    monkeypatch.setattr(fake, '_alert', lambda kind, message=None: calls.append(kind))
    assert fake._handle_room_of_truth(_jail()) is True
    assert calls == ['Idle', 'release', 'saved', 'room_of_truth', 'siren']
    assert fake._handle_room_of_truth(_jail()) is False      # checked again only after JAIL_CHECK_EVERY_S
