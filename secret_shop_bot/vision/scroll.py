"""Measure list movement between two frames.

Scroll distance per wheel notch varies (50–70px measured) and the list stops at its ends, so every
scroll is measured from the images instead of assumed. Mean pixel difference is not usable for this:
the merchant animation and chat banners change the frame on their own.
"""
from __future__ import annotations

import numpy as np
from PIL import Image

Box = tuple[int, int, int, int]


def _prep(frame: np.ndarray, box: Box, scale: float) -> np.ndarray:
    x0, y0, x1, y1 = box
    region = frame[y0:y1, x0:x1]
    gray = region.astype(np.float32).mean(axis=2)
    if scale != 1.0:
        h, w = gray.shape
        img = Image.fromarray(gray).resize((max(int(w * scale), 1), max(int(h * scale), 1)), Image.BILINEAR)
        gray = np.asarray(img, dtype=np.float32)
    return gray


def vertical_shift(before: np.ndarray, after: np.ndarray, box: Box, direction: int = 0,
                   min_overlap: float = 0.2, scale: float = 0.5) -> tuple[int, float, float]:
    """Pixels the content inside `box` moved vertically between the frames.

    Positive = content moved up (the list scrolled down). direction=+1/-1 restricts the search to
    that sign (0 = both). Returns (shift in frame pixels, residual at that shift, residual at zero)."""
    a, b = _prep(before, box, scale), _prep(after, box, scale)
    h = a.shape[0]
    max_s = int(h * (1 - min_overlap))

    def residual(s: int) -> float:
        if s >= 0:
            return float(np.abs(a[s:] - b[:h - s]).mean())
        return float(np.abs(a[:h + s] - b[-s:]).mean())

    lo = 0 if direction > 0 else -max_s
    hi = 0 if direction < 0 else max_s
    zero = residual(0)
    best = min(range(lo, hi + 1), key=residual)
    return round(best / scale), residual(best), zero


# Item-icon column of the list at 1280×720 (x range). Icons are opaque and differ per row, unlike the
# price/Buy column (identical across rows) and the semi-transparent rows over the static background.
ICON_COLUMN = (548, 652)
PATCH_H = 96


def track_shift(before: np.ndarray, after: np.ndarray, box: Box, direction: int = 0) -> int | None:
    """Shift measured by following patches of the item-icon column from `before` into `after`.

    Unambiguous even when several rows look alike (same price, same Buy button), which fools the
    whole-region comparison (rows repeat every ~144px, so 216 and 72 both "fit"). Returns None when
    no patch could be followed confidently."""
    import cv2

    h, w = before.shape[:2]
    sx = w / 1280
    x0, x1 = int(ICON_COLUMN[0] * sx), int(ICON_COLUMN[1] * sx)
    _, y0, _, y1 = box
    col_a = cv2.cvtColor(before[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    col_b = cv2.cvtColor(after[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    ph = int(PATCH_H * sx)
    span = col_a.shape[0]
    votes = []
    for top in np.linspace(0, span - ph, 5).astype(int):
        patch = col_a[top:top + ph]
        if patch.std() < 12:  # empty background between icons: nothing distinctive to follow
            continue
        res = cv2.matchTemplate(col_b, patch, cv2.TM_CCOEFF_NORMED)[:, 0]
        best = int(res.argmax())
        if res[best] < 0.85:
            continue  # patch scrolled out of view, or covered
        shift = int(top) - best
        if direction > 0 and shift < -4 or direction < 0 and shift > 4:
            continue
        votes.append(shift)
    if not votes:
        return None
    votes.sort()
    median = votes[len(votes) // 2]
    agreeing = [v for v in votes if abs(v - median) <= 4]
    if len(agreeing) < max(1, (len(votes) + 1) // 2):
        return None
    return int(round(sum(agreeing) / len(agreeing)))


def moved(before: np.ndarray, after: np.ndarray, box: Box, direction: int = 0) -> int:
    """Signed shift if the list really moved, else 0. Icon tracking first; whole-region fallback."""
    try:
        tracked = track_shift(before, after, box, direction)
    except ImportError:  # OpenCV missing (non-template modes): fallback only
        tracked = None
    if tracked is not None:
        return tracked if abs(tracked) >= 6 else 0
    shift, res, zero = vertical_shift(before, after, box, direction)
    if abs(shift) >= 6 and res < zero * 0.7:
        return shift
    return 0


def region_diff(a: np.ndarray, b: np.ndarray, box: Box) -> float:
    x0, y0, x1, y1 = box
    ra = a[y0:y1, x0:x1].astype(np.int16)
    rb = b[y0:y1, x0:x1].astype(np.int16)
    return float(np.abs(ra - rb).mean())
