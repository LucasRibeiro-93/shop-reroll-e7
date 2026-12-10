"""Phase 3 acceptance for template mode: 100% correct on the reference screenshots."""
from pathlib import Path

import pytest

cv2 = pytest.importorskip("cv2")
yaml = pytest.importorskip("yaml")

from secret_shop_bot.config import build_config  # noqa: E402
from secret_shop_bot.vision.template import TemplateDetector, best_match  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
LABELS = yaml.safe_load((FIXTURES / "labels.yaml").read_text(encoding="utf-8"))
SCREENS = {k: v for k, v in LABELS.items() if "screen" in v}
ROWS = {k: v for k, v in LABELS.items() if "row" in v}


@pytest.fixture(scope="module")
def det():
    return TemplateDetector(build_config({"detection": {"mode": "template"}}))


def frame(name):
    img = cv2.imread(str(FIXTURES / f"{name}.png"), cv2.IMREAD_COLOR)
    assert img is not None, name
    return img


@pytest.mark.parametrize("name", SCREENS)
def test_screen_kind(det, name):
    assert det.screen_kind(frame(name)) == SCREENS[name]["screen"]


@pytest.mark.parametrize("name", [k for k, v in SCREENS.items() if v["screen"] == "shop"])
def test_targets_and_state(det, name):
    found = [(d.name, d.available) for d in det.find_targets(frame(name))]
    expected = [(t["name"], t["available"]) for t in SCREENS[name]["targets"]]
    assert found == expected


@pytest.mark.parametrize("name", [k for k, v in SCREENS.items() if v["screen"] == "shop"])
def test_buy_box_is_on_the_buy_button(det, name):
    img = frame(name)
    for d in det.find_targets(img):
        x, y, w, h = d.buy_box
        assert (w, h) == (182, 53)
        # The Buy button sits at the right edge of the list, on the same row as the icon.
        assert 1040 <= x <= 1090
        assert d.box[1] < y < d.box[1] + d.box[3]


def test_available_matches_are_confident(det):
    for name in ("shop_mystic_available", "shop_covenant_available"):
        (d,) = det.find_targets(frame(name))
        assert d.confidence_template >= det.threshold


@pytest.mark.parametrize("name", [k for k, v in SCREENS.items() if v["screen"] == "buy_dialog"])
def test_dialog_item(det, name):
    item, score = det.dialog_item(frame(name))
    assert item == SCREENS[name]["dialog_item"], score


@pytest.mark.parametrize("name", ROWS)
def test_template_matches_original_row_crop(det, name):
    img = frame(name)
    scores = {n: best_match(img, t)[0] for n, t in det.targets.items()}
    assert max(scores, key=scores.get) == ROWS[name]["row"]
    assert scores[ROWS[name]["row"]] >= det.threshold


def test_other_frame_sizes_are_scaled(det):
    img = cv2.resize(frame("shop_covenant_available"), (1283, 722))
    (d,) = det.find_targets(img)
    assert d.name == "Covenant Bookmarks" and d.available
    assert 1040 <= d.buy_box[0] <= 1095


def test_factory_builds_template_detector():
    from secret_shop_bot.vision.base import create_detector
    assert isinstance(create_detector(build_config({"detection": {"mode": "template"}})), TemplateDetector)


@pytest.mark.parametrize("name", [k for k, v in SCREENS.items() if v["screen"] == "shop" and v["targets"]])
def test_real_rows_have_price_coin(det, name):
    from secret_shop_bot.vision.template import best_match as bm, crop as cr
    img = frame(name)
    (d,) = det.find_targets(img)
    # Recover the icon position from the row box and check the coin score has margin over the floor.
    dx0, dy0, _, _ = det.layout.raw["row"]["box"]
    ix, iy = d.box[0] - dx0, d.box[1] - dy0
    score = bm(cr(img, det.layout.row_part("price_coin_search", ix, iy)), det.price_coin)[0]
    assert score >= det.ROW_COIN_MIN_SCORE + 0.1, score


# Positions where, without the price-coin check, the pasted icon is detected as a *buyable* row
# (its derived Buy box lands on a real green button). Verified when the check was added.
@pytest.mark.parametrize("x, y", [(480, 100), (540, 120), (590, 100)])
def test_notification_icon_is_not_a_buyable_row(det, x, y):
    """After a purchase the game shows the bought item's icon as a notification near the top.
    Simulate it by pasting the Mystic icon onto a shop with no targets: it must not become a row."""
    img = frame("shop_top_no_targets").copy()
    icon = det.targets["Mystic Medals"]
    h, w = icon.shape[:2]
    img[y:y + h, x:x + w] = icon
    assert det.find_targets(img) == []


def test_notification_does_not_hide_the_real_row(det):
    img = frame("shop_mystic_available").copy()
    icon = det.targets["Covenant Bookmarks"]
    h, w = icon.shape[:2]
    img[95:95 + h, 620:620 + w] = icon  # fake notification above the list
    assert [(d.name, d.available) for d in det.find_targets(img)] == [("Mystic Medals", True)]


@pytest.mark.parametrize("name", [k for k, v in SCREENS.items() if v["screen"] == "shop"])
def test_notification_visible(det, name):
    assert det.notification_visible(frame(name)) == SCREENS[name].get("notification", False)


@pytest.mark.parametrize("name", [k for k, v in SCREENS.items() if v.get("notification")])
def test_real_notification_never_becomes_a_row(det, name):
    """The notification icon is matched with high confidence (0.77–0.92), so check that none of the
    detections sits in the notification band and none is buyable."""
    for d in det.find_targets(frame(name)):
        assert not d.available
        assert d.box[1] > 150


@pytest.mark.parametrize("name, expected", [
    ("shop_mystic_bought", [True, False, True, True]),
    ("shop_covenant_bought", [True, True, True, False]),
    ("shop_mystic_available", [True, True, True, True]),
])
def test_find_rows_by_price_coin(det, name, expected):
    rows = det.find_rows(frame(name))
    assert [r.available for r in rows] == expected
    ys = [r.buy_box[1] for r in rows]
    assert all(140 <= b - a <= 150 for a, b in zip(ys, ys[1:]))  # rows are ~145px apart


@pytest.mark.parametrize("item", ["Covenant Bookmarks", "Mystic Medals"])
def test_coinless_icon_in_row_column_is_a_row_not_a_notification(det, item):
    """Same rule for every target: a target icon without a visible price coin is a notification only if it's
    outside the list's icon column. A dimmed (bought) icon half under the top bar sits in the column."""
    src = {"Covenant Bookmarks": ("shop_covenant_bought", 558, 539),
           "Mystic Medals": ("shop_mystic_bought", 559, 318)}[item]
    fixture, ix, iy = src
    icon = frame(fixture)[iy:iy + 86, ix:ix + 84]          # the real dimmed row icon
    base = frame("bought_row_under_header")
    in_column = base.copy()
    in_column[30:116, 559:643] = icon                      # where the live bug happened
    assert not det.notification_visible(in_column)
    outside = base.copy()
    outside[50:136, 490:574] = icon                        # where real notifications appeared (x=483, 517)
    assert det.notification_visible(outside)


def test_scroll_measure_is_not_fooled_by_lookalike_rows():
    """Live bug: several identical-looking rows (Hero, 29,000, 1/1 Buy) made a 216px scroll read as 72px."""
    from secret_shop_bot.vision.scroll import moved
    a = cv2.imread(str(FIXTURES / "scroll_lookalike_rows_before.jpg"))
    b = cv2.imread(str(FIXTURES / "scroll_lookalike_rows_after.jpg"))
    assert abs(moved(a, b, (420, 90, 1265, 720), direction=1) - 216) <= 3
    assert moved(a, a, (420, 90, 1265, 720), direction=1) == 0
