import ctypes
import sys
import threading

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


def test_parse_hotkey():
    from secret_shop_bot.core.hotkey import HotkeyError, parse_hotkey
    assert parse_hotkey("F12") == (0, 0x7B)
    assert parse_hotkey("Ctrl+F12") == (0x2, 0x7B)
    assert parse_hotkey("ctrl + shift + F11") == (0x6, 0x7A)
    assert parse_hotkey("Pause") == (0, 0x13)
    with pytest.raises(HotkeyError):
        parse_hotkey("Hyper+F12")
    with pytest.raises(HotkeyError):
        parse_hotkey("F25")


def test_global_hotkey_fires_without_focus():
    """Registers Ctrl+F24 (unused on any normal keyboard) and synthesizes the key press."""
    from secret_shop_bot.core.hotkey import HotkeyListener
    hit = threading.Event()
    with HotkeyListener({"Ctrl+F24": hit.set}):
        kb = ctypes.windll.user32.keybd_event
        kb(0x11, 0, 0, 0)       # Ctrl down
        kb(0x87, 0, 0, 0)       # F24 down
        kb(0x87, 0, 2, 0)       # F24 up
        kb(0x11, 0, 2, 0)       # Ctrl up
        assert hit.wait(2.0)
