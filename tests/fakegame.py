"""A fake Epic Seven Secret Shop built from the fixture screenshots, for offline flow tests.

- The list is a tall image made by stacking the list area of several shop screenshots; the wheel
  moves a viewport over it (clamped at both ends), like the real game.
- Clicks are hit-tested against the layout's buttons and the detected Buy buttons of target rows.
- It records every click so tests can assert what was (and wasn't) pressed.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from secret_shop_bot.vision.layout import Layout

FIXTURES = Path(__file__).parent / "fixtures"
LIST_Y0, LIST_Y1 = 90, 720


def load(name: str) -> np.ndarray:
    img = cv2.imread(str(FIXTURES / f"{name}.png"), cv2.IMREAD_COLOR)
    assert img is not None, name
    return img


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, dt: float) -> None:
        self.now += max(dt, 0.001)


class FakeGame:
    def __init__(self, detector, segments: list[str], start_offset: int = 0, px_per_notch: int = 60,
                 base: str = "shop_top_no_targets"):
        self.det = detector
        self.base = load(base)
        parts = [load(s)[LIST_Y0:LIST_Y1] for s in segments]
        self.tall = np.vstack(parts)
        self.view_h = LIST_Y1 - LIST_Y0
        self.max_offset = self.tall.shape[0] - self.view_h
        self.offset = min(start_offset, self.max_offset)
        self.px_per_notch = px_per_notch
        self.layout = Layout.for_frame(1280, 720)
        self.state = "shop"
        self.dialog_item: str | None = None
        self.clicks: list[tuple[str, int, int]] = []
        self.wheel_calls: list[int] = []
        self.override: list[np.ndarray] = []   # frames shown once each (in order) before the normal shop
        self.after_buy: list[np.ndarray] = []  # e.g. notification frames shown right after a purchase
        self.bought_segments: list[str] | None = None  # list contents after a purchase (row now 0/1)
        self.lose_wheel = 0                    # number of wheel messages to ignore
        self.lose_click: dict[str, int] = {}   # button name -> number of its next clicks to ignore
        self.next_shops: list[list[str]] = []  # list contents after each confirmed refresh
        self.on_state = None                   # callback(state) after every state change

    def _set_state(self, state: str) -> None:
        self.state = state
        if self.on_state:
            self.on_state(state)

    def _build(self, segments: list[str], keep_offset: bool = False) -> None:
        self.tall = np.vstack([load(s)[LIST_Y0:LIST_Y1] for s in segments])
        self.max_offset = self.tall.shape[0] - self.view_h
        if not keep_offset:
            self.offset = 0  # the game puts a new shop's list on top

    # --- capturer API ---------------------------------------------------------------
    def grab(self) -> np.ndarray:
        if self.state == "shop" and self.override:
            return self.override.pop(0)
        if self.state == "buy_dialog":
            return load(f"dialog_buy_{'mystic' if self.dialog_item == 'Mystic Medals' else 'covenant'}")
        if self.state == "refresh_dialog":
            return load("dialog_refresh")
        return self.shop_frame()

    def shop_frame(self) -> np.ndarray:
        frame = self.base.copy()
        frame[LIST_Y0:LIST_Y1] = self.tall[self.offset:self.offset + self.view_h]
        return frame

    def close(self):
        pass

    # --- input API --------------------------------------------------------------------
    def _inside(self, name: str, x: int, y: int) -> bool:
        x0, y0, x1, y1 = self.layout.button(name)
        return x0 <= x < x1 and y0 <= y < y1

    def _lost(self, name: str) -> bool:
        """True (and counts it) if this click must be ignored, like a click the real game didn't register."""
        if self.lose_click.get(name, 0) > 0:
            self.lose_click[name] -= 1
            return True
        return False

    def click(self, x: int, y: int, hold_s: float = 0.0) -> None:
        if self.state == "shop":
            if self._inside("refresh", x, y):
                self.clicks.append(("refresh", x, y))
                if self._lost("refresh"):
                    return
                self._set_state("refresh_dialog")
                return
            for d in self.det.find_targets(self.grab()):
                bx, by, bw, bh = d.buy_box
                if bx <= x < bx + bw and by <= y < by + bh:
                    self.clicks.append((f"row_buy:{d.name}", x, y))
                    if self._lost("row_buy"):
                        return
                    self.dialog_item = d.name
                    self._set_state("buy_dialog")
                    return
            self.clicks.append(("shop_other", x, y))
        elif self.state == "buy_dialog":
            for name in ("buy_dialog_cancel", "buy_dialog_buy"):
                if self._inside(name, x, y):
                    self.clicks.append((name, x, y))
                    if self._lost(name):
                        return
                    if name == "buy_dialog_buy":
                        self.override = list(self.after_buy)
                        if self.bought_segments:
                            self._build(self.bought_segments, keep_offset=True)
                    self._set_state("shop")
                    return
            self.clicks.append(("dialog_other", x, y))
        elif self.state == "refresh_dialog":
            for name in ("refresh_dialog_cancel", "refresh_dialog_confirm"):
                if self._inside(name, x, y):
                    self.clicks.append((name, x, y))
                    if self._lost(name):
                        return
                    if name == "refresh_dialog_confirm" and self.next_shops:
                        self.override = []
                        self._build(self.next_shops.pop(0))
                    self._set_state("shop")
                    return
            self.clicks.append(("dialog_other", x, y))

    def wheel(self, x: int, y: int, notches: int, interval_s: float = 0.0) -> None:
        self.wheel_calls.append(notches)
        if self.lose_wheel > 0:
            self.lose_wheel -= 1
            return
        if self.state == "shop":
            self.offset = int(np.clip(self.offset - notches * self.px_per_notch, 0, self.max_offset))

    def names(self) -> list[str]:
        return [c[0] for c in self.clicks]
