"""Read gold and skystones from the top bar of the game (plan 4.5), with OpenCV digit templates.

The two balances are white digits on the dark top bar: "<gold coin>+ 31,281,704  <skystone>+ 22,648".
Each white connected component is a candidate; digits and commas are told apart by their size and
position on the text line, and every digit is classified against templates in assets/templates/digits/
(cut from the labeled fixtures by tools/calibrate). A reading is only returned when both numbers have
exactly the "1,234,567" format; anything doubtful (dimmed screen behind a dialog, animation, unknown
glyph) gives None, and the caller falls back to its own bookkeeping.

All work happens in reference space (layout reference_size, 1280×720), like the template detector.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from secret_shop_bot.vision.layout import LAYOUT_PATH, TEMPLATES_DIR, Layout, load_layout_raw

DIGITS_DIR = TEMPLATES_DIR / "digits"
# Every digit is compared as a fixed-size crop of the screen centered on its component, at native size
# (digits measure 5–11 × 15–16 px). Leave-one-fixture-out on the fixtures: no errors, margin >= 0.07.
GLYPH_W, GLYPH_H = 14, 18
NUMBER_RE = re.compile(r"^\d{1,3}(,\d{3})*$")


@dataclass(frozen=True)
class Balance:
    gold: int
    skystones: int


@dataclass
class Glyph:
    x: int
    y: int
    w: int
    h: int
    crop: np.ndarray                 # GLYPH_H×GLYPH_W whiteness around the component's center

    @property
    def bottom(self) -> int:
        return self.y + self.h


def white_mask(img: np.ndarray) -> np.ndarray:
    """White text: low saturation, high brightness (the coin, the skystone and the bar are colored or dark)."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return ((hsv[:, :, 1] < 60) & (hsv[:, :, 2] > 190)).astype(np.uint8)


def components(img: np.ndarray) -> list[Glyph]:
    """White connected components of a BGR image, each with a fixed-size whiteness crop around it."""
    n, _, stats, _ = cv2.connectedComponentsWithStats(white_mask(img), connectivity=8)
    pad = max(GLYPH_W, GLYPH_H)
    white = cv2.copyMakeBorder(img.min(axis=2), pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0)
    white = white.astype(np.float32) / 255.0
    out = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        if area < 3:
            continue
        x0 = pad + int(round(x + w / 2 - GLYPH_W / 2))
        y0 = pad + y - 1
        out.append(Glyph(x, y, w, h, white[y0:y0 + GLYPH_H, x0:x0 + GLYPH_W].copy()))
    return out


def split_line(glyphs: list[Glyph]) -> tuple[list[Glyph], list[Glyph]]:
    """(digits, commas) on the text line. Rejects the '+' signs and bits of the coin/skystone icons,
    which sit higher, lower or are shorter than the digits."""
    lo, hi = BalanceReader.DIGIT_H
    tall = [g for g in glyphs if lo <= g.h <= hi and g.w <= BalanceReader.DIGIT_MAX_W]
    if not tall:
        return [], []
    top = float(np.median([g.y for g in tall]))
    bottom = float(np.median([g.bottom for g in tall]))
    digits = [g for g in tall if abs(g.y - top) <= 2 and abs(g.bottom - bottom) <= 2]
    # Commas hang just below the baseline (measured: top 3–4 px above it, bottom 2–3 px below).
    commas = [g for g in glyphs if g.h <= 8 and g.w <= 5 and g.y >= bottom - 6 and bottom < g.bottom <= bottom + 5]
    return digits, commas


def group_numbers(digits: list[Glyph], commas: list[Glyph], max_gap: int) -> list[list[tuple[str, Glyph]]]:
    """Tokens left to right, split into numbers wherever the horizontal gap exceeds max_gap."""
    tokens = sorted([("d", g) for g in digits] + [(",", g) for g in commas], key=lambda t: t[1].x)
    groups: list[list[tuple[str, Glyph]]] = []
    end = None
    for tok in tokens:
        if end is None or tok[1].x - end > max_gap:
            groups.append([])
        groups[-1].append(tok)
        end = max(end or 0, tok[1].x + tok[1].w)
    return groups


def match(crop: np.ndarray, template: np.ndarray) -> float:
    """Correlation of a glyph crop with a digit template, tolerating a 1 px misalignment."""
    padded = cv2.copyMakeBorder(template, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    return float(cv2.matchTemplate(padded, crop, cv2.TM_CCOEFF_NORMED).max())


class BalanceReader:
    DIGIT_H = (12, 19)        # digit height in reference pixels (measured 15–16)
    DIGIT_MAX_W = 13          # measured 5 ("1") to 11
    NUMBER_GAP = 20           # digits/commas of one number are <= 6 px apart; gold → skystones is ~50 px
    MIN_SCORE = 0.80          # glyph-to-template correlation needed to accept a digit
    MIN_MARGIN = 0.03         # best digit must beat the runner-up by this much

    def __init__(self, templates_dir: Path = DIGITS_DIR, layout_path: Path = LAYOUT_PATH):
        raw = load_layout_raw(str(layout_path))
        self.ref_w, self.ref_h = raw["reference_size"]
        self.roi = Layout.for_frame(self.ref_w, self.ref_h, str(layout_path)).roi("balance")
        self.templates: dict[str, np.ndarray] = {}
        for d in "0123456789":
            img = cv2.imread(str(templates_dir / f"{d}.png"), cv2.IMREAD_GRAYSCALE)
            if img is None:
                raise FileNotFoundError(f"template de dígito não encontrado: {templates_dir / f'{d}.png'} "
                                        "(rode python -m secret_shop_bot.tools.calibrate)")
            self.templates[d] = img.astype(np.float32) / 255.0

    def _area(self, frame: np.ndarray) -> np.ndarray:
        h, w = frame.shape[:2]
        if (w, h) != (self.ref_w, self.ref_h):
            frame = cv2.resize(frame, (self.ref_w, self.ref_h), interpolation=cv2.INTER_AREA)
        x0, y0, x1, y1 = self.roi
        return frame[y0:y1, x0:x1]

    def classify(self, glyph: Glyph) -> tuple[str | None, float]:
        scores = sorted(((match(glyph.crop, tpl), d) for d, tpl in self.templates.items()), reverse=True)
        (best, digit), (second, _) = scores[0], scores[1]
        if best >= self.MIN_SCORE and best - second >= self.MIN_MARGIN:
            return digit, best
        return None, best

    def read_text(self, frame: np.ndarray) -> list[str] | None:
        """The numbers as shown on screen (e.g. ['31,281,704', '22,648']); None if any digit is unsure."""
        digits, commas = split_line(components(self._area(frame)))
        texts = []
        for group in group_numbers(digits, commas, self.NUMBER_GAP):
            if all(kind == "," for kind, _ in group):
                continue  # a stray comma-shaped speck away from the numbers
            chars = []
            for kind, g in group:
                if kind == ",":
                    chars.append(",")
                    continue
                d, _ = self.classify(g)
                if d is None:
                    return None
                chars.append(d)
            # A comma can only sit between digits: one at either end is a speck (e.g. purchase sparkles).
            texts.append("".join(chars).strip(","))
        return texts

    def read(self, frame: np.ndarray) -> Balance | None:
        """Gold and skystones, or None unless both numbers were read with confidence and proper format."""
        texts = self.read_text(frame)
        if not texts or len(texts) != 2 or not all(NUMBER_RE.match(t) for t in texts):
            return None
        gold, sky = (int(t.replace(",", "")) for t in texts)
        return Balance(gold=gold, skystones=sky)


def glyphs_for_training(frame: np.ndarray, expected: tuple[int, int],
                        layout_path: Path = LAYOUT_PATH) -> list[tuple[str, np.ndarray]]:
    """(digit, glyph crop) pairs from a frame whose balance is known. Used by tools/calibrate."""
    raw = load_layout_raw(str(layout_path))
    ref = tuple(raw["reference_size"])
    if (frame.shape[1], frame.shape[0]) != ref:
        frame = cv2.resize(frame, ref, interpolation=cv2.INTER_AREA)
    x0, y0, x1, y1 = Layout.for_frame(*ref, str(layout_path)).roi("balance")
    digits, _ = split_line(components(frame[y0:y1, x0:x1]))
    digits.sort(key=lambda g: g.x)
    labels = "".join(str(v) for v in expected)
    if len(digits) != len(labels):
        raise ValueError(f"esperava {len(labels)} dígitos ({expected}), encontrei {len(digits)}")
    return [(c, g.crop) for c, g in zip(labels, digits)]


def build_digit_templates(samples: list[tuple[str, np.ndarray]], out_dir: Path = DIGITS_DIR) -> list[Path]:
    """Average the glyph crops of each digit and save them as d.png (0–9)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for d in "0123456789":
        glyphs = [g for c, g in samples if c == d]
        if not glyphs:
            raise ValueError(f"nenhuma amostra do dígito {d}: inclua um saldo que o contenha em balance_sources")
        path = out_dir / f"{d}.png"
        cv2.imwrite(str(path), np.clip(np.mean(glyphs, axis=0) * 255, 0, 255).astype(np.uint8))
        written.append(path)
    return written
