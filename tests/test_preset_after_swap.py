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


def test_a_requested_preset_names_the_map_until_its_routine_is_loaded(monkeypatch):
    # Maple2 2026-12-13: a recalibration between the request and the load read the old map's cache
    bot_mod = importlib.import_module('src.modules.bot')
    _settings(monkeypatch, {1: {'command_book': 'nl', 'routine': 'nightroad3vac'}})
    bot = bot_mod.Bot.__new__(bot_mod.Bot)
    bot.pending_content, bot.command_book_path = None, None
    loaded = []

    class Routine:
        path = os.path.join('resources', 'routines', 'wildhunter', 'nightroad2vac.csv')

        def load(self, path):
            loaded.append((path, config.capture.pending_routine))

    class Capture:
        pending_routine = None
        force_recalibrate = False
        calibrated = True

    capture = Capture()
    monkeypatch.setattr(config, 'routine', Routine(), raising=False)
    monkeypatch.setattr(config, 'capture', capture, raising=False)
    monkeypatch.setattr(config, 'gui', None, raising=False)
    monkeypatch.setattr(bot_mod.winsound, 'Beep', lambda *a: None)
    monkeypatch.setattr(bot, 'load_commands', lambda path: None, raising=False)
    monkeypatch.setattr(bot_mod.Bot, 'RELOAD_RECALIBRATE_TIMEOUT', 0)

    bot.request_preset(1)
    command_book, routine = config.preset_paths(1)
    assert capture.pending_routine == routine                       # from the request on
    bot._reload_content(command_book, routine)
    assert loaded == [(routine, routine)]                           # still so while the routine loads
    assert capture.pending_routine is None                          # the loaded routine names the map again


def test_a_preset_requested_before_the_capture_exists_is_still_queued(monkeypatch):
    bot_mod = importlib.import_module('src.modules.bot')
    _settings(monkeypatch, {1: {'command_book': 'nl', 'routine': 'nightroad3vac'}})
    bot = bot_mod.Bot.__new__(bot_mod.Bot)
    bot.pending_content = None
    monkeypatch.setattr(config, 'routine', None, raising=False)
    monkeypatch.setattr(config, 'capture', None, raising=False)
    bot.request_preset(1)
    assert bot.pending_content == config.preset_paths(1)


def test_going_back_to_the_loaded_preset_calls_the_earlier_request_off(monkeypatch):
    bot_mod = importlib.import_module('src.modules.bot')
    _settings(monkeypatch, {1: {'command_book': 'nl', 'routine': 'nightroad3vac'},
                            2: {'command_book': 'wildhunter', 'routine': 'nightroad2vac'}})
    bot = bot_mod.Bot.__new__(bot_mod.Bot)
    bot.pending_content = None

    class Routine:
        path = config.preset_paths(2)[1]

    capture = type('Capture', (), {'pending_routine': None})()
    monkeypatch.setattr(config, 'routine', Routine(), raising=False)
    monkeypatch.setattr(config, 'capture', capture, raising=False)
    bot.request_preset(1)
    assert capture.pending_routine == config.preset_paths(1)[1]
    bot.request_preset(2)                           # preset 2 is the one loaded
    assert capture.pending_routine is None and bot.pending_content is None


def test_a_newer_request_made_while_a_routine_loads_is_not_wiped(monkeypatch):
    bot_mod = importlib.import_module('src.modules.bot')
    bot = bot_mod.Bot.__new__(bot_mod.Bot)
    bot.pending_content, bot.command_book_path = None, None
    capture = type('Capture', (), {'pending_routine': None, 'force_recalibrate': False, 'calibrated': True})()

    class Routine:
        path = 'old.csv'

        def load(self, path):
            capture.pending_routine = 'newer.csv'   # another swap asked for meanwhile

    monkeypatch.setattr(config, 'routine', Routine(), raising=False)
    monkeypatch.setattr(config, 'capture', capture, raising=False)
    monkeypatch.setattr(bot_mod.winsound, 'Beep', lambda *a: None)
    monkeypatch.setattr(bot, 'load_commands', lambda path: None, raising=False)
    monkeypatch.setattr(bot_mod.Bot, 'RELOAD_RECALIBRATE_TIMEOUT', 0)
    bot._reload_content('book.py', 'new.csv')
    assert capture.pending_routine == 'newer.csv'
