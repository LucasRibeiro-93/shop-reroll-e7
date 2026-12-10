import random

import numpy as np
import pytest

from secret_shop_bot.config import build_config
from secret_shop_bot.core.coords import norm_rect_to_px, norm_to_px, parse_point, px_to_norm
from secret_shop_bot.core.humanize import Humanizer
from secret_shop_bot.core.imageutil import crop_norm, frame_diff, is_black, load_frame, save_frame


def test_norm_to_px_corners_and_clamp():
    assert norm_to_px(0, 0, 1280, 720) == (0, 0)
    assert norm_to_px(1, 1, 1280, 720) == (1279, 719)
    assert norm_to_px(1.2, -0.1, 1280, 720) == (1279, 0)
    x, y = norm_to_px(0.5, 0.5, 1280, 720)
    assert px_to_norm(x, y, 1280, 720) == pytest.approx((0.5, 0.5), abs=1e-3)


def test_norm_rect_to_px():
    assert norm_rect_to_px((0.0, 0.0, 0.5, 0.5), 1001, 801) == (0, 0, 500, 400)


def test_parse_point():
    assert parse_point("0.95,0.05") == (0.95, 0.05)
    with pytest.raises(ValueError):
        parse_point("950,50")
    with pytest.raises(ValueError):
        parse_point("abc")


def test_click_points_stay_in_central_region():
    h = Humanizer(build_config().humanize, random.Random(1))
    pts = [h.click_point(100, 200, 50, 20) for _ in range(2000)]
    xs, ys = zip(*pts)
    # central 60% of a 50×20 box at (100, 200): x in [110, 140], y in [204, 216]
    assert min(xs) >= 110 and max(xs) <= 140
    assert min(ys) >= 204 and max(ys) <= 216
    assert len(set(pts)) > 50  # not always the same pixel


def test_delays_within_bounds():
    cfg = build_config().humanize
    h = Humanizer(cfg, random.Random(2))
    holds = [h.hold_s() for _ in range(500)]
    assert 0.06 <= min(holds) and max(holds) <= 0.14
    delays = [h.action_delay_s() for _ in range(5000)]
    assert 0.35 < float(np.median(delays)) < 0.55
    assert max(delays) <= cfg.action_delay_max_ms / 1000
    assert sum(d > 1.5 for d in delays) / len(delays) < 0.02
    its = [h.iteration_delay_s() for _ in range(2000)]
    assert min(its) >= 1.5
    assert 25 <= h.next_long_break_after() <= 60


def test_image_helpers(tmp_path):
    black = np.zeros((10, 20, 3), np.uint8)
    flat = np.full((10, 20, 3), 128, np.uint8)
    noisy = np.random.default_rng(0).integers(0, 255, (10, 20, 3), dtype=np.uint8)
    assert is_black(black) and is_black(flat) and not is_black(noisy)
    assert frame_diff(black, black) == 0
    assert frame_diff(black, flat) == 128
    assert frame_diff(black, np.zeros((5, 5, 3), np.uint8)) == float("inf")
    assert crop_norm(noisy, 0.5, 0.0, 1.0, 0.5).shape == (5, 10, 3)

    bgr = noisy.copy()
    bgr[0, 0] = (255, 0, 0)  # pure blue in BGR
    back = load_frame(save_frame(bgr, tmp_path / "f.png"))
    assert np.array_equal(back, bgr)
