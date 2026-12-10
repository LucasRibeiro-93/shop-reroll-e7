"""Randomized timing and click placement (plan section 6). All parameters come from config.humanize."""
from __future__ import annotations

import math
import random
from types import SimpleNamespace


class Humanizer:
    def __init__(self, cfg: SimpleNamespace, rng: random.Random | None = None):
        self.cfg = cfg
        self.rng = rng or random.Random()

    def click_point(self, left: int, top: int, width: int, height: int) -> tuple[int, int]:
        """A point inside the central `click_area_fraction` of the box, normal-distributed around its center."""
        half = self.cfg.click_area_fraction / 2
        sigma = half / 2  # ±2σ spans the allowed region; samples outside are redrawn (truncated normal)

        def offset() -> float:
            while True:
                v = self.rng.gauss(0.0, sigma)
                if -half <= v <= half:
                    return v

        x = left + width * (0.5 + offset())
        y = top + height * (0.5 + offset())
        return int(round(x)), int(round(y))

    def hold_s(self) -> float:
        lo, hi = self.cfg.click_hold_ms
        return self.rng.uniform(lo, hi) / 1000

    def action_delay_s(self) -> float:
        """Log-normal: median action_delay_median_ms, rarely above ~3× the median."""
        mu = math.log(self.cfg.action_delay_median_ms / 1000)
        return min(self.rng.lognormvariate(mu, self.cfg.action_delay_sigma), self.cfg.action_delay_max_ms / 1000)

    def iteration_delay_s(self) -> float:
        lo, hi = self.cfg.iteration_delay_s
        d = self.rng.uniform(lo, hi)
        if self.rng.random() < self.cfg.iteration_tail_chance:
            d *= self.rng.uniform(1.5, 3.0)
        return d

    def next_long_break_after(self) -> int:
        lo, hi = self.cfg.long_break_every
        return self.rng.randint(int(lo), int(hi))

    def long_break_s(self) -> float:
        return self.rng.uniform(*self.cfg.long_break_s)

    def hesitate(self) -> bool:
        return self.rng.random() < self.cfg.hesitation_chance
