"""OpenCV template detector (plan 4.2).

All matching happens in reference space (layout reference_size, 1280×720): frames of another size
are resized first and the resulting boxes are scaled back to the frame's pixels.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

from secret_shop_bot.vision.base import Detection, Detector
from secret_shop_bot.vision.layout import (LAYOUT_PATH, TEMPLATES_DIR, Box, Layout, inside, load_layout_raw,
                                           to_xywh)

SCREEN_TEMPLATES = ("shop_title", "buy_dialog_text", "refresh_dialog_text")


def load_template(path: Path) -> np.ndarray:
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None:
        raise FileNotFoundError(f"template não encontrado: {path} (rode python -m secret_shop_bot.tools.calibrate)")
    return img


def match_peaks(image: np.ndarray, tpl: np.ndarray, threshold: float, max_peaks: int = 10) -> list[tuple[float, int, int]]:
    """All non-overlapping matches >= threshold as (score, x, y), best first."""
    th, tw = tpl.shape[:2]
    if image.shape[0] < th or image.shape[1] < tw:
        return []
    res = cv2.matchTemplate(image, tpl, cv2.TM_CCOEFF_NORMED)
    peaks = []
    while len(peaks) < max_peaks:
        _, score, _, (x, y) = cv2.minMaxLoc(res)
        if score < threshold:
            break
        peaks.append((float(score), x, y))
        res[max(y - th // 2, 0):y + th // 2 + 1, max(x - tw // 2, 0):x + tw // 2 + 1] = -1
    return peaks


def best_match(image: np.ndarray, tpl: np.ndarray) -> tuple[float, int, int]:
    th, tw = tpl.shape[:2]
    if image.shape[0] < th or image.shape[1] < tw:
        return 0.0, 0, 0
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(image, tpl, cv2.TM_CCOEFF_NORMED))
    return float(score), x, y


def crop(img: np.ndarray, box: Box) -> np.ndarray:
    x0, y0, x1, y1 = box
    return img[y0:y1, x0:x1]


def green_fraction(img: np.ndarray, box: Box) -> float:
    """Share of bright, saturated green pixels in a region (the active Buy button's gradient)."""
    hsv = cv2.cvtColor(crop(img, box), cv2.COLOR_BGR2HSV)
    h, s, v = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    return float(((h > 35) & (h < 85) & (s > 80) & (v > 90)).mean())


class TemplateDetector(Detector):
    # Measured on the fixtures: active 1/1 button ≈ 16% bright green pixels, bought 0/1 button = 0%.
    AVAILABLE_MIN_GREEN = 0.05
    # A bought row is dimmed, which lowers its icon score (0.83 measured). Matches between this and the
    # main threshold are accepted only when the row is NOT available, so they can never trigger a purchase.
    BOUGHT_MIN_SCORE = 0.75
    DIALOG_MIN_MARGIN = 0.10  # best target must beat the runner-up by this much in the buy dialog
    # The price coin must be next to the icon for the match to count as a shop row.
    # Measured: real rows (available or bought) 0.97–0.99; anything else, including notifications, <= 0.65.
    ROW_COIN_MIN_SCORE = 0.85
    # Post-purchase notification: target icon in the top band without a price coin.
    # Measured: notifications 0.77 (Covenant) / 0.92 (Mystic); no notification <= 0.41.
    NOTIFICATION_MIN_SCORE = 0.65
    COIN_OFFSET = (511, -2)  # price coin position relative to the item icon (measured)
    # Item icons of list rows are always in this column (measured 558–560 on every row).
    # Notifications were measured at x=483 and x=517.
    ROW_ICON_X = 559
    ROW_ICON_X_TOL = 12

    def __init__(self, cfg: SimpleNamespace, templates_dir: Path = TEMPLATES_DIR, layout_path: Path = LAYOUT_PATH):
        self.threshold = cfg.detection.template_threshold
        self.ref_w, self.ref_h = load_layout_raw(str(layout_path))["reference_size"]
        self.layout = Layout.for_frame(self.ref_w, self.ref_h, str(layout_path))
        self.targets = {t.name: load_template(templates_dir / t.template) for t in cfg.targets}
        self.screens = {n: load_template(templates_dir / f"{n}.png") for n in SCREEN_TEMPLATES}
        self.price_coin = load_template(templates_dir / "price_coin.png")
        self._dialog_tpls = {
            name: [(s, cv2.resize(tpl, None, fx=s, fy=s, interpolation=cv2.INTER_AREA))
                   for s in self.layout.dialog_icon_scales]
            for name, tpl in self.targets.items()
        }

    # --- reference-space helpers ------------------------------------------------
    def _to_ref(self, frame: np.ndarray) -> tuple[np.ndarray, float, float]:
        h, w = frame.shape[:2]
        if (w, h) == (self.ref_w, self.ref_h):
            return frame, 1.0, 1.0
        return cv2.resize(frame, (self.ref_w, self.ref_h), interpolation=cv2.INTER_AREA), w / self.ref_w, h / self.ref_h

    @staticmethod
    def _back(box: Box, sx: float, sy: float) -> tuple[int, int, int, int]:
        x0, y0, x1, y1 = box
        return to_xywh((round(x0 * sx), round(y0 * sy), round(x1 * sx), round(y1 * sy)))

    # --- Detector API -------------------------------------------------------------
    def screen_scores(self, frame: np.ndarray) -> dict[str, float]:
        f, _, _ = self._to_ref(frame)
        return {n: best_match(crop(f, self.layout.roi(n)), tpl)[0] for n, tpl in self.screens.items()}

    def screen_kind(self, frame: np.ndarray) -> str:
        s = self.screen_scores(frame)
        # Dialogs first: the shop title is still faintly visible (dimmed) behind them.
        if s["buy_dialog_text"] >= self.threshold:
            return "buy_dialog"
        if s["refresh_dialog_text"] >= self.threshold:
            return "refresh_dialog"
        if s["shop_title"] >= self.threshold:
            return "shop"
        return "unknown"

    def is_available(self, frame_ref: np.ndarray, buy_box: Box) -> bool:
        return green_fraction(frame_ref, buy_box) >= self.AVAILABLE_MIN_GREEN

    def is_shop_row(self, frame_ref: np.ndarray, icon_x: int, icon_y: int) -> bool:
        """True if the price coin sits where a real shop row has it, relative to the icon."""
        x0, y0, x1, y1 = self.layout.row_part("price_coin_search", icon_x, icon_y)
        if not inside((x0, y0, x1, y1), self.ref_w, self.ref_h):
            return False
        return best_match(crop(frame_ref, (x0, y0, x1, y1)), self.price_coin)[0] >= self.ROW_COIN_MIN_SCORE

    def find_rows(self, frame: np.ndarray) -> list[Detection]:
        """Every fully visible shop row (any item), found by its price coin. name is ''."""
        f, sx, sy = self._to_ref(frame)
        rx0, ry0, _, _ = roi = self.layout.roi("list")
        dx, dy = self.COIN_OFFSET
        out = []
        for score, x, y in sorted(match_peaks(crop(f, roi), self.price_coin, self.ROW_COIN_MIN_SCORE, 15),
                                  key=lambda p: p[2]):
            ix, iy = rx0 + x - dx, ry0 + y - dy
            buy = self.layout.row_part("buy_button", ix, iy)
            if not inside(buy, self.ref_w, self.ref_h):
                continue
            out.append(Detection(name="", box=self._back(self.layout.row_part("box", ix, iy), sx, sy),
                                 buy_box=self._back(buy, sx, sy), available=self.is_available(f, buy),
                                 confidence_template=score))
        return out

    def notification_candidates(self, frame: np.ndarray) -> list[dict]:
        """Every target icon in the notification band, with why it is (not) taken as a notification."""
        f, _, _ = self._to_ref(frame)
        rx0, ry0, _, _ = roi = self.layout.roi("notification")
        area = crop(f, roi)
        out = []
        for name, tpl in self.targets.items():
            for score, x, y in match_peaks(area, tpl, self.NOTIFICATION_MIN_SCORE, max_peaks=3):
                X, Y = rx0 + x, ry0 + y
                in_row_column = abs(X - self.ROW_ICON_X) <= self.ROW_ICON_X_TOL
                shop_row = self.is_shop_row(f, X, Y)
                out.append({"item": name, "x": X, "y": Y, "score": round(score, 3),
                            "has_price_coin": shop_row, "in_row_column": in_row_column,
                            "is_notification": not shop_row and not in_row_column})
        return out

    def notification_visible(self, frame: np.ndarray) -> bool:
        # A target icon with no price coin next to it is a notification, unless it sits in the list's
        # icon column: then it's a real row scrolled half under the top bar (its coin hidden), for any
        # target (seen live with a bought Mystic; the same applies to Covenant).
        return any(c["is_notification"] for c in self.notification_candidates(frame))

    def find_targets(self, frame: np.ndarray) -> list[Detection]:
        """Target rows in the list. Only meaningful when screen_kind(frame) == 'shop'.

        Rows covered by the post-purchase notification's sparkles can be missed until it fades:
        callers check notification_visible() and wait before trusting the result."""
        f, sx, sy = self._to_ref(frame)
        rx0, ry0, _, _ = roi = self.layout.roi("list")
        area = crop(f, roi)
        floor = min(self.threshold, self.BOUGHT_MIN_SCORE)
        hits: list[tuple[float, str, int, int]] = []
        for name, tpl in self.targets.items():
            hits += [(score, name, rx0 + x, ry0 + y) for score, x, y in match_peaks(area, tpl, floor)]

        # Keep the best target per location (icons of different items never overlap legitimately).
        hits.sort(reverse=True)
        kept: list[tuple[float, str, int, int]] = []
        for hit in hits:
            if all(abs(hit[2] - k[2]) > 40 or abs(hit[3] - k[3]) > 40 for k in kept):
                kept.append(hit)

        out = []
        for score, name, x, y in sorted(kept, key=lambda h: h[3]):
            buy = self.layout.row_part("buy_button", x, y)
            if not inside(buy, self.ref_w, self.ref_h):
                continue  # row cut at the bottom edge; it'll be fully visible after the next scroll
            if not self.is_shop_row(f, x, y):
                continue  # icon outside a shop row (e.g. the post-purchase notification)
            available = self.is_available(f, buy)
            if available and score < self.threshold:
                continue  # weak match on an active row: not trusted
            out.append(Detection(
                name=name,
                box=self._back(self.layout.row_part("box", x, y), sx, sy),
                buy_box=self._back(buy, sx, sy),
                available=available,
                confidence_template=score,
            ))
        return out

    def dialog_item(self, frame: np.ndarray) -> tuple[str | None, float]:
        """Which target is shown in the buy dialog. (None, best score) if no confident, unambiguous match."""
        f, _, _ = self._to_ref(frame)
        area = crop(f, self.layout.roi("buy_dialog_item"))
        scores = {name: max(best_match(area, t)[0] for _, t in tpls) for name, tpls in self._dialog_tpls.items()}
        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        best_name, best = ranked[0]
        runner_up = ranked[1][1] if len(ranked) > 1 else 0.0
        if best >= self.threshold and best - runner_up >= self.DIALOG_MIN_MARGIN:
            return best_name, best
        return None, best
