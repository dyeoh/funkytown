"""Preset selection: first usable preset at startup; restored preset kept if still usable."""

import pytest
from src.common import config
from src.common.local_settings import local_settings

FULL = {'command_book': 'kanna', 'routine': 'farm', 'auto_ardent': False}


@pytest.fixture
def presets(monkeypatch):
    table = {}
    monkeypatch.setattr(local_settings, 'get_preset', lambda n: table.get(n))
    monkeypatch.setattr(config, 'current_preset', None)
    monkeypatch.setattr(config, 'save_preset', lambda n: setattr(config, 'current_preset', n))
    return table


def test_first_available_skips_empty_and_incomplete(presets):
    presets[1] = None
    presets[2] = {'command_book': 'kanna', 'routine': ''}
    presets[3] = FULL
    assert config.first_available_preset() == 3


def test_no_preset_configured(presets):
    assert config.first_available_preset() is None
    assert config.startup_preset() is None
    assert not config.ensure_current_preset()


def test_startup_keeps_usable_restored_preset(presets):
    presets[1] = presets[2] = FULL
    config.current_preset = 2
    assert config.startup_preset() == 2


def test_startup_replaces_restored_preset_that_was_removed(presets):
    presets[3] = FULL
    config.current_preset = 1
    assert config.startup_preset() == 3


def test_ensure_defaults_to_first_available(presets):
    presets[2] = FULL
    assert config.ensure_current_preset()
    assert config.current_preset == 2
