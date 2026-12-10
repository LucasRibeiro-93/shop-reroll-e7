"""Find the game window, query/resize its client area, convert coordinates."""
from __future__ import annotations

import ctypes
import logging
from dataclasses import dataclass
from ctypes import wintypes

from secret_shop_bot.core import win32
from secret_shop_bot.core.coords import norm_to_px

log = logging.getLogger(__name__)


class WindowError(RuntimeError):
    pass


@dataclass
class GameWindow:
    hwnd: int
    title: str

    def exists(self) -> bool:
        return bool(win32.user32.IsWindow(self.hwnd))

    def is_minimized(self) -> bool:
        return bool(win32.user32.IsIconic(self.hwnd))

    def is_foreground(self) -> bool:
        return win32.user32.GetForegroundWindow() == self.hwnd

    def client_size(self) -> tuple[int, int]:
        r = wintypes.RECT()
        if not win32.user32.GetClientRect(self.hwnd, ctypes.byref(r)):
            raise WindowError(f"GetClientRect falhou: {win32.last_error('GetClientRect')}")
        return r.right - r.left, r.bottom - r.top

    def client_origin(self) -> tuple[int, int]:
        """Top-left of the client area in screen coordinates."""
        return self.client_to_screen(0, 0)

    def client_to_screen(self, x: int, y: int) -> tuple[int, int]:
        pt = wintypes.POINT(x, y)
        win32.user32.ClientToScreen(self.hwnd, ctypes.byref(pt))
        return pt.x, pt.y

    def screen_to_client(self, x: int, y: int) -> tuple[int, int]:
        pt = wintypes.POINT(x, y)
        win32.user32.ScreenToClient(self.hwnd, ctypes.byref(pt))
        return pt.x, pt.y

    def cursor_in_client(self) -> tuple[int, int] | None:
        """Current mouse position in client pixels, or None if it's outside the client area."""
        pt = wintypes.POINT()
        win32.user32.GetCursorPos(ctypes.byref(pt))
        x, y = self.screen_to_client(pt.x, pt.y)
        w, h = self.client_size()
        return (x, y) if 0 <= x < w and 0 <= y < h else None

    def norm_to_client(self, nx: float, ny: float) -> tuple[int, int]:
        w, h = self.client_size()
        return norm_to_px(nx, ny, w, h)

    def resize_client(self, width: int, height: int) -> None:
        """Resize so the *client* area is width×height, without moving/activating the window."""
        wr, cr = wintypes.RECT(), wintypes.RECT()
        win32.user32.GetWindowRect(self.hwnd, ctypes.byref(wr))
        win32.user32.GetClientRect(self.hwnd, ctypes.byref(cr))
        dw = (wr.right - wr.left) - (cr.right - cr.left)
        dh = (wr.bottom - wr.top) - (cr.bottom - cr.top)
        flags = win32.SWP_NOMOVE | win32.SWP_NOZORDER | win32.SWP_NOACTIVATE
        if not win32.user32.SetWindowPos(self.hwnd, None, 0, 0, width + dw, height + dh, flags):
            raise WindowError(str(win32.last_error("SetWindowPos")))

    def children(self) -> list[tuple[int, str, str]]:
        """(hwnd, class, title) for every child window — the game may render into one."""
        found: list[tuple[int, str, str]] = []

        @win32.WNDENUMPROC
        def cb(h, _):
            found.append((h, win32.class_name(h), win32.window_text(h)))
            return True

        win32.user32.EnumChildWindows(self.hwnd, cb, 0)
        return found


def list_windows(title: str, match: str = "exact") -> list[GameWindow]:
    wanted = title.casefold()
    found: list[GameWindow] = []

    @win32.WNDENUMPROC
    def cb(hwnd, _):
        if not win32.user32.IsWindowVisible(hwnd):
            return True
        text = win32.window_text(hwnd)
        ok = text.casefold() == wanted if match == "exact" else wanted in text.casefold()
        if ok:
            found.append(GameWindow(hwnd, text))
        return True

    win32.user32.EnumWindows(cb, 0)
    return found


def find_window(title: str, match: str = "exact") -> GameWindow:
    wins = list_windows(title, match)
    if not wins:
        raise WindowError(f"janela '{title}' não encontrada (title_match={match}). O jogo está aberto?")
    if len(wins) > 1:
        names = "; ".join(f"0x{w.hwnd:X} '{w.title}'" for w in wins)
        raise WindowError(f"mais de uma janela corresponde a '{title}': {names}. Use title_match: exact")
    return wins[0]


def ensure_client_size(win: GameWindow, expected: tuple[int, int], auto_resize: bool) -> None:
    if win.is_minimized():
        raise WindowError("a janela do jogo está minimizada; ela precisa ficar visível (pode ficar atrás de outras)")
    size = win.client_size()
    if size == tuple(expected):
        return
    if not auto_resize:
        raise WindowError(f"área cliente é {size[0]}×{size[1]}, esperado {expected[0]}×{expected[1]} "
                          f"(window.auto_resize está desligado)")
    log.info("redimensionando área cliente de %s×%s para %s×%s", *size, *expected)
    win.resize_client(*expected)
    size = win.client_size()
    if size != tuple(expected):
        raise WindowError(f"não consegui redimensionar: área cliente ficou {size[0]}×{size[1]}, "
                          f"esperado {expected[0]}×{expected[1]}. Ajuste manualmente ou mude client_size")
