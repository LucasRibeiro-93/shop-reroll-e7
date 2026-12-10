"""Input backends. Coordinates are client-area pixels of the game window.

- postmessage:  posts mouse messages straight to the window. The cursor doesn't move and the
                game doesn't need focus. Works only if the game reads window messages (Phase 0).
- mouse_borrow: real SendInput while the user is idle. Only implemented if Phase 0 shows
                postmessage is ignored.
"""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

from secret_shop_bot.core import win32
from secret_shop_bot.core.window import GameWindow


class InputError(RuntimeError):
    pass


def make_lparam(x: int, y: int) -> int:
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


def make_wheel_wparam(delta: int, keys: int = 0) -> int:
    return ((delta & 0xFFFF) << 16) | (keys & 0xFFFF)


class PostMessageInput:
    name = "postmessage"

    def __init__(self, window: GameWindow, sleep=time.sleep):
        self.window = window
        self.sleep = sleep

    def _post(self, hwnd, msg: int, wparam: int, lparam: int) -> None:
        if not win32.user32.PostMessageW(hwnd, msg, wparam, lparam):
            raise InputError(str(win32.last_error("PostMessageW")))

    def _target(self, x: int, y: int) -> tuple[int, int, int]:
        """Deepest visible child window under the client point, plus the point in its own client coords.

        If the game renders into a child window, messages sent to the top-level window are ignored.
        """
        hwnd = self.window.hwnd
        sx, sy = self.window.client_to_screen(x, y)
        flags = win32.CWP_SKIPINVISIBLE | win32.CWP_SKIPDISABLED | win32.CWP_SKIPTRANSPARENT
        while True:
            pt = wintypes.POINT(sx, sy)
            win32.user32.ScreenToClient(hwnd, ctypes.byref(pt))
            child = win32.user32.ChildWindowFromPointEx(hwnd, pt, flags)
            if not child or child == hwnd:
                return hwnd, pt.x, pt.y
            hwnd = child

    def move(self, x: int, y: int, buttons: int = 0) -> None:
        hwnd, cx, cy = self._target(x, y)
        self._post(hwnd, win32.WM_MOUSEMOVE, buttons, make_lparam(cx, cy))

    def click(self, x: int, y: int, hold_s: float = 0.09) -> None:
        hwnd, cx, cy = self._target(x, y)
        lp = make_lparam(cx, cy)
        self._post(hwnd, win32.WM_MOUSEMOVE, 0, lp)
        self.sleep(0.02)
        self._post(hwnd, win32.WM_LBUTTONDOWN, win32.MK_LBUTTON, lp)
        self.sleep(hold_s)
        self._post(hwnd, win32.WM_LBUTTONUP, 0, lp)

    def wheel(self, x: int, y: int, notches: int, interval_s: float = 0.06) -> None:
        """notches > 0 scrolls up (towards the top of the list), < 0 scrolls down."""
        hwnd, cx, cy = self._target(x, y)
        # The game scrolls whatever is under its last known pointer position, so move the (virtual)
        # pointer over the list first. The real cursor doesn't move.
        self._post(hwnd, win32.WM_MOUSEMOVE, 0, make_lparam(cx, cy))
        self.sleep(0.03)
        sx, sy = self.window.client_to_screen(x, y)  # WM_MOUSEWHEEL takes *screen* coordinates
        step = win32.WHEEL_DELTA if notches > 0 else -win32.WHEEL_DELTA
        for _ in range(abs(notches)):
            self._post(hwnd, win32.WM_MOUSEWHEEL, make_wheel_wparam(step), make_lparam(sx, sy))
            self.sleep(interval_s)

    def drag(self, x0: int, y0: int, x1: int, y1: int, steps: int = 14, duration_s: float = 0.35) -> None:
        """Press at (x0, y0), move to (x1, y1) holding the button, release. Dragging up scrolls the list down."""
        hwnd, cx0, cy0 = self._target(x0, y0)
        # Keep the whole gesture on the window that received the press, like a real drag (capture).
        sx0, sy0 = self.window.client_to_screen(x0, y0)
        sx1, sy1 = self.window.client_to_screen(x1, y1)
        ox, oy = sx0 - cx0, sy0 - cy0  # screen -> target-client offset
        self._post(hwnd, win32.WM_MOUSEMOVE, 0, make_lparam(cx0, cy0))
        self.sleep(0.02)
        self._post(hwnd, win32.WM_LBUTTONDOWN, win32.MK_LBUTTON, make_lparam(cx0, cy0))
        for i in range(1, steps + 1):
            t = i / steps
            t = t * t * (3 - 2 * t)  # ease in/out
            px = round(sx0 + (sx1 - sx0) * t) - ox
            py = round(sy0 + (sy1 - sy0) * t) - oy
            self.sleep(duration_s / steps)
            self._post(hwnd, win32.WM_MOUSEMOVE, win32.MK_LBUTTON, make_lparam(px, py))
        self.sleep(0.05)
        self._post(hwnd, win32.WM_LBUTTONUP, 0, make_lparam(sx1 - ox, sy1 - oy))


class MouseBorrowInput:
    name = "mouse_borrow"

    def __init__(self, window: GameWindow, **_):
        raise InputError("input.backend mouse_borrow ainda não foi implementado; só será feito se a Fase 0 "
                         "mostrar que o jogo ignora postmessage")


BACKENDS = {c.name: c for c in (PostMessageInput, MouseBorrowInput)}


def create_input(name: str, window: GameWindow):
    try:
        cls = BACKENDS[name]
    except KeyError:
        raise InputError(f"backend de entrada desconhecido: {name}") from None
    return cls(window)
