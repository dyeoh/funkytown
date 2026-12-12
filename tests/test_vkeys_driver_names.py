"""Every key the bot can name must be a key the interception driver can press.

'page up' reached the driver under that name, which it does not know (it
spells it 'pageup'), so the press raised UnknownKeyError instead of pressing.
"""

import pytest
from interception import _keycodes
from src.common import vkeys


@pytest.fixture
def sent(monkeypatch):
    """Key names handed to the driver by vkeys.key_down / key_up."""
    names = []
    monkeypatch.setattr(vkeys.interception, 'key_down', names.append)
    monkeypatch.setattr(vkeys.interception, 'key_up', names.append)
    return names


@pytest.mark.parametrize('key', sorted(vkeys.KEY_MAP))
def test_driver_knows_every_key(key):
    info = _keycodes.get_key_information(vkeys._driver_key(key))
    assert info.vk_code == vkeys.KEY_MAP[key]


@pytest.mark.parametrize('key', ['page up', 'pageup', 'Page Up', 'page down', 'pagedown'])
def test_page_keys_are_pressed_as_extended_keys(key, sent):
    vkeys.key_down(key)
    vkeys.key_up(key)

    assert len(sent) == 2
    for name in sent:
        assert _keycodes.get_key_information(name).is_extended


def test_unknown_key_is_not_sent(sent):
    vkeys.key_down('no such key')
    vkeys.key_up('no such key')

    assert sent == []
