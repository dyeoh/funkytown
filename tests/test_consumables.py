"""The consumables the bot presses: the wealth potion and the union meso coupon, and nothing else."""

import types

import pytest

from src.common import config
from src.modules import consumables
from src.modules.consumables import ConsumableManager


class Presses:
    """Stands in for vkeys.press and remembers the keys."""

    def __init__(self):
        self.keys = []

    def __call__(self, key, n=1, down_time=0.0, **_more):
        self.keys.append(key)


@pytest.fixture
def pressed(monkeypatch):
    presses = Presses()
    monkeypatch.setattr(consumables, 'press', presses)
    monkeypatch.setattr(consumables.time, 'sleep', lambda _s: None)
    monkeypatch.setattr(config, 'capture', types.SimpleNamespace(frame=None), raising=False)
    monkeypatch.setattr(ConsumableManager, '_buff_active', lambda self, name, frame: False)
    return presses


def settings(monkeypatch, **values):
    """Make the settings hold VALUES (dotted names with _ for .), and nothing else."""
    held = {name.replace('__', '.'): value for name, value in values.items()}
    monkeypatch.setattr(consumables.local_settings, 'get', lambda name, default=None: held.get(name, default))


def book(**keys):
    return types.SimpleNamespace(Key=type('Key', (), keys))


def test_a_book_without_the_keys_gets_the_common_ones(monkeypatch, pressed, capsys):
    settings(monkeypatch)
    manager = ConsumableManager()
    manager.configure(book(JUMP='alt'))
    assert manager.check_and_apply() is True
    assert pressed.keys == ['y', '7']
    assert '[Consumables] Keys loaded: wealth (y, common), union_meso (7, common)' in capsys.readouterr().out


def test_the_common_keys_come_from_the_settings(monkeypatch, pressed):
    settings(monkeypatch, consumables__wealth_key='f1', consumables__union_meso_key='f2')
    manager = ConsumableManager()
    manager.configure(book())
    manager.check_and_apply()
    assert pressed.keys == ['f1', 'f2']


def test_a_books_own_keys_win_over_the_common_ones(monkeypatch, pressed, capsys):
    settings(monkeypatch, consumables__wealth_key='f1')
    manager = ConsumableManager()
    manager.configure(book(WEALTH='2', UNION_MESO='3'))
    manager.check_and_apply()
    assert pressed.keys == ['2', '3']
    assert 'wealth (2, command book), union_meso (3, command book)' in capsys.readouterr().out


def test_the_older_name_of_the_wealth_key_is_still_read(monkeypatch, pressed):
    settings(monkeypatch)
    manager = ConsumableManager()
    manager.configure(book(WEALTH_POTION='k'))
    manager.check_and_apply()
    assert pressed.keys == ['k', '7']


def test_the_other_buffs_are_never_pressed_though_a_book_names_them(monkeypatch, pressed):
    settings(monkeypatch)
    manager = ConsumableManager()
    manager.configure(book(UNION_MESO='7', WEALTH='y', EXP_BUFF='n', MUSH_BUFF='m', DOUBLE_EXP='u', UNION_LUCK='4'))
    manager.check_and_apply()
    assert pressed.keys == ['y', '7']


def test_an_empty_setting_turns_a_consumable_off(monkeypatch, pressed, capsys):
    settings(monkeypatch, consumables__wealth_key='', consumables__union_meso_key=None)
    manager = ConsumableManager()
    manager.configure(book())
    assert manager.check_and_apply() is False
    assert pressed.keys == []
    assert 'Keys loaded' not in capsys.readouterr().out


def test_a_module_without_a_key_class_gets_the_common_keys(monkeypatch, pressed):
    settings(monkeypatch)
    manager = ConsumableManager()
    manager.configure(types.SimpleNamespace())
    manager.check_and_apply()
    assert pressed.keys == ['y', '7']


def test_each_is_pressed_once_until_its_cooldown_is_over(monkeypatch, pressed):
    settings(monkeypatch)
    now = [1000.0]
    monkeypatch.setattr(consumables.time, 'time', lambda: now[0])
    manager = ConsumableManager()
    manager.configure(book())
    manager.check_and_apply()
    now[0] += consumables.WEALTH_COOLDOWN - 1
    assert manager.check_and_apply() is False
    now[0] += 2
    assert manager.check_and_apply() is True
    assert pressed.keys == ['y', '7', 'y', '7']


def test_nothing_is_pressed_once_the_meso_cap_is_reached(monkeypatch, pressed):
    settings(monkeypatch)
    manager = ConsumableManager()
    manager.configure(book())
    manager.meso_capped = True
    assert manager.check_and_apply() is False
    assert pressed.keys == []


def test_a_buff_that_is_still_showing_is_not_pressed_again(monkeypatch, pressed):
    settings(monkeypatch)
    monkeypatch.setattr(ConsumableManager, '_buff_active', lambda self, name, frame: name == 'wealth')
    manager = ConsumableManager()
    manager.configure(book())
    manager.check_and_apply()
    assert pressed.keys == ['7']


def test_the_bot_loop_buffs_first_and_takes_the_consumables_right_after():
    # the loop itself cannot be run in a test (it needs the whole bot): its source is read instead
    import ast
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / 'src' / 'modules' / 'bot.py'
    calls = [
        (node.lineno, ast.unparse(node.func))
        for node in ast.walk(ast.parse(source.read_text(encoding='utf-8')))
        if isinstance(node, ast.Call)
    ]
    wanted = [
        'release_all_mobbing_keys',
        'self.command_book.buff.main',
        'self.consumables.check_and_apply',
        'restore_all_mobbing_keys',
    ]
    lines = [next(line for line, name in sorted(calls) if name == call) for call in wanted]
    assert lines == sorted(lines), 'the buffs come before the consumables, with the mobbing keys up around both'
    assert lines[-1] - lines[0] == len(wanted) - 1, 'the four calls follow each other directly'
