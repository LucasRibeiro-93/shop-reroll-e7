"""Phase 4 flows against the fake game (built from the fixture screenshots)."""
import random

import pytest

pytest.importorskip("cv2")

from fakegame import FakeClock, FakeGame, load  # noqa: E402
from secret_shop_bot.config import build_config  # noqa: E402
from secret_shop_bot.core.audit import Audit  # noqa: E402
from secret_shop_bot.core.humanize import Humanizer  # noqa: E402
from secret_shop_bot.flows import DryRunViolation, ShopBot, UnexpectedScreen  # noqa: E402
from secret_shop_bot.vision.template import TemplateDetector  # noqa: E402

SPENDING = {"buy_dialog_buy", "refresh_dialog_confirm"}


@pytest.fixture(scope="module")
def det():
    return TemplateDetector(build_config({"detection": {"mode": "template"}}))


def make_bot(det, game, tmp_path, dry_run=True, seed=0):
    cfg = build_config({"detection": {"mode": "template"}, "dry_run": dry_run})
    clock = FakeClock()
    audit = Audit(tmp_path / "runs", session="test")
    bot = ShopBot(cfg, game, game, det, audit, Humanizer(cfg.humanize, random.Random(seed)),
                  sleep=clock.sleep, clock=clock)
    return bot


@pytest.fixture
def scroll_game(det):
    # Mystic (available) in the 1st screen, Covenant (available) in the 2nd, nothing in the 3rd.
    return FakeGame(det, ["shop_mystic_available", "shop_covenant_available", "shop_top_no_targets"],
                    start_offset=400)


@pytest.mark.parametrize("seed", [0, 1, 2, 3])
def test_dry_run_scan_finds_both_targets_cancels_and_reaches_end(det, scroll_game, tmp_path, seed):
    bot = make_bot(det, scroll_game, tmp_path, seed=seed)
    result = bot.scan_shop(from_top=True)

    assert result.reached_end
    assert scroll_game.offset == scroll_game.max_offset
    assert result.seen == [("Mystic Medals", True), ("Covenant Bookmarks", True)]
    assert [(p.item, p.outcome) for p in result.purchases] == [("Mystic Medals", "dry_run"),
                                                                ("Covenant Bookmarks", "dry_run")]
    names = scroll_game.names()
    assert names == ["row_buy:Mystic Medals", "buy_dialog_cancel", "row_buy:Covenant Bookmarks", "buy_dialog_cancel"]
    assert not SPENDING & set(names)


def test_scroll_to_top_from_the_middle(det, scroll_game, tmp_path):
    bot = make_bot(det, scroll_game, tmp_path)
    bot.scroll_to_top()
    assert scroll_game.offset == 0


def test_lost_wheel_message_is_not_mistaken_for_end_of_list(det, scroll_game, tmp_path):
    scroll_game.offset = 0
    scroll_game.lose_wheel = 1  # first scroll after the top check is swallowed
    bot = make_bot(det, scroll_game, tmp_path)
    result = bot.scan_shop(from_top=False)
    assert result.reached_end and scroll_game.offset == scroll_game.max_offset
    assert [s[0] for s in result.seen] == ["Mystic Medals", "Covenant Bookmarks"]


def test_scroll_never_skips_a_row(det, scroll_game, tmp_path):
    """Even with a fast wheel (more px per notch than estimated), each step stays below the safe max."""
    scroll_game.px_per_notch = 95
    scroll_game.offset = 0
    bot = make_bot(det, scroll_game, tmp_path)
    offsets = [0]
    real_wheel = scroll_game.wheel

    def spy(x, y, n, interval_s=0.0):
        real_wheel(x, y, n, interval_s)
        offsets.append(scroll_game.offset)
    scroll_game.wheel = spy
    result = bot.scan_shop(from_top=False)
    assert result.reached_end
    safe = (720 - 90) - bot.ROW_HEIGHT_PX
    settled = [b - a for a, b in zip(offsets, offsets[1:])]
    # Net movement between consecutive scans (after any correction) never exceeds the safe max.
    assert all(step <= safe + 2 * 95 for step in settled)
    assert [s[0] for s in result.seen] == ["Mystic Medals", "Covenant Bookmarks"]


def test_dry_run_refresh_opens_dialog_and_cancels(det, scroll_game, tmp_path):
    bot = make_bot(det, scroll_game, tmp_path)
    assert bot.refresh_flow() is False
    assert scroll_game.names() == ["refresh", "refresh_dialog_cancel"]


def test_dry_run_blocks_spending_buttons_at_the_lowest_level(det, tmp_path):
    game = FakeGame(det, ["shop_covenant_available"])
    bot = make_bot(det, game, tmp_path)
    for name in SPENDING:
        with pytest.raises(DryRunViolation):
            bot.click_button(name, load("dialog_buy_covenant"))
    assert game.clicks == []


def test_dialog_showing_another_item_is_cancelled(det, tmp_path):
    game = FakeGame(det, ["shop_covenant_available"])
    bot = make_bot(det, game, tmp_path, dry_run=False)
    frame = bot.settled_shop()
    (target,) = det.find_targets(frame)
    target.name = "Mystic Medals"  # pretend the row was detected as Mystic; the dialog shows Covenant
    result = bot.buy_flow(target, frame)
    assert result.outcome == "mismatch"
    assert game.names()[-1] == "buy_dialog_cancel"
    assert "buy_dialog_buy" not in game.names()


def test_unexpected_screen_stops_with_screenshot(det, tmp_path):
    game = FakeGame(det, ["shop_covenant_available"])
    bot = make_bot(det, game, tmp_path)
    game.state = "refresh_dialog"  # something else is open
    with pytest.raises(UnexpectedScreen) as e:
        bot.expect("shop")
    assert e.value.screenshot.exists()


def test_real_purchase_waits_for_notification_then_confirms_bought(det, tmp_path):
    game = FakeGame(det, ["shop_covenant_available"])
    # After confirming: the notification shows for a while, then the row is 0/1.
    game.after_buy = [load("notification_a")] * 4
    game.bought_segments = ["shop_covenant_bought"]
    bot = make_bot(det, game, tmp_path, dry_run=False)
    frame = bot.settled_shop()
    (target,) = det.find_targets(frame)
    result = bot.buy_flow(target, frame)
    assert result.outcome == "bought"
    assert game.names() == ["row_buy:Covenant Bookmarks", "buy_dialog_buy"]


def test_real_purchase_not_confirmed_is_reported(det, tmp_path):
    game = FakeGame(det, ["shop_covenant_available"])
    game.after_buy = []  # the purchase silently fails: the row never turns 0/1
    bot = make_bot(det, game, tmp_path, dry_run=False)
    frame = bot.settled_shop()
    (target,) = det.find_targets(frame)
    assert bot.buy_flow(target, frame).outcome == "not_confirmed"


def test_audit_records_events_and_screenshots(det, scroll_game, tmp_path):
    bot = make_bot(det, scroll_game, tmp_path)
    bot.scan_shop(from_top=True)
    bot.refresh_flow()
    csv_text = (bot.audit.dir / "events.csv").read_text(encoding="utf-8")
    for event in ("target_found", "dry_run_buy", "scan_done", "dry_run_refresh"):
        assert event in csv_text
    assert list((bot.audit.dir / "purchases").glob("*_dialog.png"))
    bot.audit.close()


def test_dialog_test_refuses_outside_dry_run(det, tmp_path):
    game = FakeGame(det, ["shop_mystic_bought"])
    bot = make_bot(det, game, tmp_path, dry_run=False)
    with pytest.raises(DryRunViolation):
        bot.dialog_test()
    assert game.clicks == []


def test_scroll_that_never_reaches_the_list_is_not_taken_as_end(det, scroll_game, tmp_path):
    """Live bug: from the top, two scrolls were ignored and the scan ended after one view.
    Now it retries; if the list still won't move it stops instead of skipping the rest of the list."""
    scroll_game.offset = 0
    scroll_game.lose_wheel = 2  # the first scroll and its retry are lost
    bot = make_bot(det, scroll_game, tmp_path)
    result = bot.scan_shop(from_top=False)
    assert result.reached_end and scroll_game.offset == scroll_game.max_offset
    assert [s[0] for s in result.seen] == ["Mystic Medals", "Covenant Bookmarks"]


def test_list_that_never_scrolls_stops_with_error(det, scroll_game, tmp_path):
    scroll_game.offset = 0
    scroll_game.lose_wheel = 100
    bot = make_bot(det, scroll_game, tmp_path)
    with pytest.raises(UnexpectedScreen, match="não rolou"):
        bot.scan_shop(from_top=False)


def test_refresh_confirm_not_registered_is_clicked_again(det, tmp_path):
    """Live bug (run 2026-11-14_203837): the Confirm click was lost and the dialog stayed open.
    Now it clicks Confirm again while the dialog is still showing, and counts one refresh."""
    game = FakeGame(det, ["shop_covenant_available", "shop_top_no_targets"])
    game.next_shops = [["shop_mystic_bought", "shop_top_no_targets"]]
    game.lose_click = {"refresh_dialog_confirm": 1}
    bot = make_bot(det, game, tmp_path, dry_run=False)
    assert bot.refresh_flow() is True
    assert game.names() == ["refresh", "refresh_dialog_confirm", "refresh_dialog_confirm"]
    assert bot.audit.refresh_no == 1
    assert "click_retry" in (bot.audit.dir / "events.csv").read_text(encoding="utf-8")
    bot.audit.close()


def test_refresh_confirm_never_registered_stops_after_retries(det, tmp_path):
    game = FakeGame(det, ["shop_covenant_available", "shop_top_no_targets"])
    game.next_shops = [["shop_mystic_bought", "shop_top_no_targets"]]
    game.lose_click = {"refresh_dialog_confirm": 100}
    bot = make_bot(det, game, tmp_path, dry_run=False)
    with pytest.raises(UnexpectedScreen):
        bot.refresh_flow()
    retries = bot.cfg.stop.unexpected_screen_retries
    assert game.names().count("refresh_dialog_confirm") == retries + 1
    assert bot.audit.refresh_no == 0
    bot.audit.close()


@pytest.mark.parametrize("button, expected", [
    ("refresh", ["refresh", "refresh", "refresh_dialog_confirm"]),
    ("refresh_dialog_confirm", ["refresh", "refresh_dialog_confirm", "refresh_dialog_confirm"]),
])
def test_ignored_refresh_clicks_are_retried_once_each(det, tmp_path, button, expected):
    game = FakeGame(det, ["shop_covenant_available", "shop_top_no_targets"])
    game.next_shops = [["shop_mystic_bought", "shop_top_no_targets"]]
    game.lose_click = {button: 1}
    bot = make_bot(det, game, tmp_path, dry_run=False)
    assert bot.refresh_flow() is True
    assert game.names() == expected
    assert bot.audit.refresh_no == 1
    bot.audit.close()


def test_ignored_buy_clicks_are_retried(det, tmp_path):
    game = FakeGame(det, ["shop_covenant_available"])
    game.after_buy = [load("notification_a")] * 2
    game.bought_segments = ["shop_covenant_bought"]
    game.lose_click = {"row_buy": 1, "buy_dialog_buy": 1}
    bot = make_bot(det, game, tmp_path, dry_run=False)
    frame = bot.settled_shop()
    (target,) = det.find_targets(frame)
    assert bot.buy_flow(target, frame).outcome == "bought"
    assert game.names() == ["row_buy:Covenant Bookmarks"] * 2 + ["buy_dialog_buy"] * 2


def test_ignored_clicks_are_retried_quickly(det, tmp_path):
    """The retry happens right after NO_REACTION_S, not after a long timeout."""
    game = FakeGame(det, ["shop_covenant_available", "shop_top_no_targets"])
    game.next_shops = [["shop_mystic_bought", "shop_top_no_targets"]]
    bot = make_bot(det, game, tmp_path, dry_run=False)
    bot.hz.action_delay_s = lambda: 0.0
    bot.refresh_flow()
    normal = bot.clock()
    game2 = FakeGame(det, ["shop_covenant_available", "shop_top_no_targets"])
    game2.next_shops = [["shop_mystic_bought", "shop_top_no_targets"]]
    game2.lose_click = {"refresh": 1, "refresh_dialog_confirm": 1}
    bot2 = make_bot(det, game2, tmp_path / "b", dry_run=False)
    bot2.hz.action_delay_s = lambda: 0.0
    bot2.refresh_flow()
    assert bot2.clock() - normal <= 2 * (bot2.NO_REACTION_S + 0.2)
