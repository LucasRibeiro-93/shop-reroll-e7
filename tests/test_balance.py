"""Reading gold/skystones from the top bar, and how the bot uses the reading."""
import random
from types import SimpleNamespace

import pytest

cv2 = pytest.importorskip("cv2")

from fakegame import FakeClock, FakeGame, load  # noqa: E402
from secret_shop_bot.config import build_config  # noqa: E402
from secret_shop_bot.core.audit import Audit  # noqa: E402
from secret_shop_bot.core.control import Control  # noqa: E402
from secret_shop_bot.core.humanize import Humanizer  # noqa: E402
from secret_shop_bot.flows import ShopBot  # noqa: E402
from secret_shop_bot.session import apply_balance  # noqa: E402
from secret_shop_bot.runner import Runner  # noqa: E402
from secret_shop_bot.vision.balance import (Balance, BalanceReader, build_digit_templates,  # noqa: E402
                                            glyphs_for_training)
from secret_shop_bot.vision.layout import load_layout_raw  # noqa: E402
from secret_shop_bot.vision.template import TemplateDetector  # noqa: E402

SOURCES = {k.split("/")[-1][:-4]: tuple(v) for k, v in load_layout_raw()["balance_sources"].items()}
SCREEN = Balance(31_281_704, 22_648)  # top bar of shop_top_no_targets, the fake game's base frame


@pytest.fixture(scope="module")
def reader():
    return BalanceReader()


@pytest.mark.parametrize("name", sorted(SOURCES) + ["bought_covenant_under_header_synthetic"])
def test_reads_every_labeled_fixture(reader, name):
    expected = SOURCES.get(name, SOURCES["bought_row_under_header"])
    assert reader.read(load(name)) == Balance(*expected)


@pytest.mark.parametrize("size", [(1600, 900), (1920, 1080)])
def test_reads_other_window_sizes(reader, size):
    frame = cv2.resize(load("shop_top_no_targets"), size, interpolation=cv2.INTER_CUBIC)
    assert reader.read(frame) == SCREEN


@pytest.mark.parametrize("name", ["dialog_buy_covenant", "dialog_buy_mystic", "dialog_refresh"])
def test_dimmed_top_bar_behind_a_dialog_is_not_read(reader, name):
    assert reader.read(load(name)) is None


def test_a_damaged_digit_gives_no_reading(reader):
    frame = load("shop_top_no_targets")
    frame[26:42, 780:788] = 0  # black out part of a gold digit
    assert reader.read(frame) is None


def test_templates_generalize_to_unseen_screenshots(tmp_path):
    """Leave one screenshot family out of the templates and read it. Families whose digits aren't all
    present in the others are skipped."""
    family = {name: "bought_row" if name.startswith("bought_row") else name for name in SOURCES}
    frames = {name: load(name) for name in SOURCES}
    checked = 0
    for name, expected in SOURCES.items():
        samples = [s for other, bal in SOURCES.items() if family[other] != family[name]
                   for s in glyphs_for_training(frames[other], bal)]
        if len({d for d, _ in samples}) < 10:
            continue
        out = tmp_path / name
        build_digit_templates(samples, out)
        assert BalanceReader(out).read(frames[name]) == Balance(*expected), name
        checked += 1
    assert checked >= 6


# --- startup: where stop.initial_* come from -------------------------------------------------------
def test_screen_reading_replaces_the_config_values():
    cfg = build_config({"stop": {"initial_gold": 1, "initial_skystones": 2}})
    src = apply_balance(cfg, SCREEN, None, None)
    assert (cfg.stop.initial_gold, cfg.stop.initial_skystones) == (31_281_704, 22_648)
    assert src == {"gold": "lido na tela", "skystones": "lido na tela"}


def test_command_line_beats_the_screen():
    cfg = build_config()
    src = apply_balance(cfg, SCREEN, 5_000_000, None)
    assert (cfg.stop.initial_gold, cfg.stop.initial_skystones) == (5_000_000, 22_648)
    assert src["gold"] == "--gold"


def test_config_is_the_fallback_when_the_screen_cant_be_read():
    cfg = build_config({"stop": {"initial_gold": 7_000_000}})
    src = apply_balance(cfg, None, None, None)
    assert (cfg.stop.initial_gold, cfg.stop.initial_skystones) == (7_000_000, None)
    assert src == {"gold": "config.yaml", "skystones": "config.yaml"}


# --- during the session: the ledger follows the screen, only downwards ------------------------------
@pytest.fixture(scope="module")
def det():
    return TemplateDetector(build_config({"detection": {"mode": "template"}}))


def run(det, reader, tmp_path, dry_run, stop):
    cfg = build_config({"detection": {"mode": "template"}, "dry_run": dry_run, "stop": stop})
    game = FakeGame(det, ["shop_top_no_targets", "shop_top_no_targets"])
    game.next_shops = [["shop_covenant_bought", "shop_top_no_targets"]]  # a refresh must change the list
    clock, control = FakeClock(), Control()
    bot = ShopBot(cfg, game, game, det, Audit(tmp_path / "runs", session="test"),
                  Humanizer(cfg.humanize, random.Random(0)), sleep=clock.sleep, clock=clock, control=control)
    return Runner(cfg, bot, control, clock=clock, beep=lambda: None, read_balance=reader.read).run()


def test_unknown_balance_is_taken_from_the_screen(det, reader, tmp_path):
    s = run(det, reader, tmp_path, dry_run=True, stop={"max_refreshes": 1})
    # Read on the first scan, then the simulated refresh is discounted (dry-run never re-syncs).
    assert s.ledger.gold == SCREEN.gold and s.ledger.skystones == SCREEN.skystones - 3


def test_real_mode_lowers_the_ledger_to_the_screen_but_never_raises_it(det, reader, tmp_path):
    s = run(det, reader, tmp_path, dry_run=False,
            stop={"max_refreshes": 1, "initial_gold": 40_000_000, "initial_skystones": 22_000})
    assert s.ledger.gold == SCREEN.gold                 # 40M on the books, 31.3M on screen: follow the screen
    assert s.ledger.skystones == 22_000 - 3             # screen shows more (22,648): keep the safer ledger


def test_unreadable_screen_leaves_the_ledger_alone(det, tmp_path):
    blind = SimpleNamespace(read=lambda frame: None)
    s = run(det, blind, tmp_path, dry_run=False,
            stop={"max_refreshes": 1, "initial_gold": 40_000_000, "initial_skystones": 22_000})
    assert (s.ledger.gold, s.ledger.skystones) == (40_000_000, 22_000 - 3)
