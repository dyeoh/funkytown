"""After a character swap the bot loads the new preset's command book and routine."""

import importlib
import os

from src.common import config


def _settings(monkeypatch, presets):
    from src.common.local_settings import local_settings
    monkeypatch.setattr(local_settings, 'get_preset', lambda n: presets.get(n))


def test_preset_paths(monkeypatch):
    _settings(monkeypatch, {2: {'command_book': 'wildhunter', 'routine': 'nightroad2vac'},
                            3: {'command_book': 'wildhunter', 'routine': 'nope'}})
    command_book, routine = config.preset_paths(2)
    assert command_book.endswith(os.path.join('command_books', 'wildhunter.py'))
    assert routine.endswith(os.path.join('routines', 'wildhunter', 'nightroad2vac.csv'))
    assert config.preset_paths(3) is None       # routine file missing
    assert config.preset_paths(4) is None       # not configured


def test_request_preset_queues_only_a_different_routine(monkeypatch):
    bot_mod = importlib.import_module('src.modules.bot')
    _settings(monkeypatch, {1: {'command_book': 'nl', 'routine': 'nightroad3vac'},
                            2: {'command_book': 'wildhunter', 'routine': 'nightroad2vac'}})
    bot = bot_mod.Bot.__new__(bot_mod.Bot)
    bot.pending_content = None

    class Routine:
        path = os.path.join('resources', 'routines', 'wildhunter', 'nightroad2vac.csv')

    monkeypatch.setattr(config, 'routine', Routine(), raising=False)
    bot.request_preset(2)
    assert bot.pending_content is None          # already loaded
    bot.request_preset(1)
    assert bot.pending_content == config.preset_paths(1)
