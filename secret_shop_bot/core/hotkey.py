"""Global hotkeys via RegisterHotKey (ctypes, no dependency). They work while the game or any other
window has focus. While the bot runs, these keys are taken system-wide (e.g. F12 in a browser)."""
from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes
from typing import Callable

from secret_shop_bot.core import win32

log = logging.getLogger(__name__)

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
MOD_NOREPEAT = 0x4000

user32 = win32.user32
win32._sig(user32.RegisterHotKey, wintypes.BOOL, wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
win32._sig(user32.UnregisterHotKey, wintypes.BOOL, wintypes.HWND, ctypes.c_int)
win32._sig(user32.GetMessageW, wintypes.BOOL, ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
win32._sig(user32.PostThreadMessageW, wintypes.BOOL, wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
win32._sig(kernel32.GetCurrentThreadId, wintypes.DWORD)


class HotkeyError(RuntimeError):
    pass


MODIFIERS = {"ALT": 0x1, "CTRL": 0x2, "CONTROL": 0x2, "SHIFT": 0x4}
NAMED_KEYS = {"PAUSE": 0x13, "SCROLLLOCK": 0x91, "INSERT": 0x2D, "HOME": 0x24, "END": 0x23}


def vk_code(name: str) -> int:
    """'F1'..'F24', a letter/digit, or Pause/ScrollLock/Insert/Home/End."""
    n = name.strip().upper().replace(" ", "")
    if n.startswith("F") and n[1:].isdigit() and 1 <= int(n[1:]) <= 24:
        return 0x70 + int(n[1:]) - 1
    if len(n) == 1 and n.isalnum():
        return ord(n)
    if n in NAMED_KEYS:
        return NAMED_KEYS[n]
    raise HotkeyError(f"tecla não suportada: {name!r} (use F1–F24, uma letra, um dígito ou Pause/ScrollLock)")


def parse_hotkey(spec: str) -> tuple[int, int]:
    """'Ctrl+Shift+F12' -> (modifiers, vk)."""
    *mods, key = [p for p in spec.split("+") if p.strip()]
    flags = 0
    for m in mods:
        try:
            flags |= MODIFIERS[m.strip().upper()]
        except KeyError:
            raise HotkeyError(f"modificador desconhecido {m!r} em {spec!r} (use Ctrl, Alt, Shift)") from None
    return flags, vk_code(key)


class HotkeyListener:
    """Registers the keys on a background thread that pumps its message queue."""

    def __init__(self, bindings: dict[str, Callable[[], None]]):
        self.bindings = {i + 1: (key, parse_hotkey(key), fn) for i, (key, fn) in enumerate(bindings.items())}
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._errors: list[str] = []

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="hotkeys", daemon=True)
        self._thread.start()
        self._ready.wait(2.0)
        if self._errors:
            self.stop()
            raise HotkeyError("; ".join(self._errors))

    def _run(self) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()
        registered = []
        for hk_id, (key, (mods, vk), _) in self.bindings.items():
            if user32.RegisterHotKey(None, hk_id, MOD_NOREPEAT | mods, vk):
                registered.append(hk_id)
            else:
                self._errors.append(f"não consegui registrar {key} (outro programa já usa essa tecla?)")
        self._ready.set()
        try:
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY and msg.wParam in self.bindings:
                    key, _, fn = self.bindings[msg.wParam]
                    log.info("tecla %s", key)
                    try:
                        fn()
                    except Exception:  # never let a callback kill the listener
                        log.exception("erro no atalho %s", key)
        finally:
            for hk_id in registered:
                user32.UnregisterHotKey(None, hk_id)

    def stop(self) -> None:
        if self._thread and self._thread.is_alive():
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            self._thread.join(2.0)

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()
