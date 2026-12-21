"""Phase 5: the loop, stop conditions, panic/pause and pacing, against the fake game."""
import random
from pathlib import Path

import pytest

pytest.importorskip("cv2")

from fakegame import FakeClock, FakeGame, load  # noqa: E402
from secret_shop_bot.config import build_config  # noqa: E402
from secret_shop_bot.core.audit import Audit  # noqa: E402
from secret_shop_bot.core.control import Control  # noqa: E402
from secret_shop_bot.core.humanize import Humanizer  # noqa: E402
from secret_shop_bot.flows import ShopBot  # noqa: E402
from secret_shop_bot.runner import Runner, format_summary  # noqa: E402
from secret_shop_bot.vision.template import TemplateDetector  # noqa: E402

SPENDING = {"buy_dialog_buy", "refresh_dialog_confirm"}
BOTH = ["shop_mystic_available", "shop_covenant_available", "shop_top_no_targets"]


@pytest.fixture(scope="module")
def det():
    return TemplateDetector(build_config({"detection": {"mode": "template"}}))


def setup(det, game, tmp_path, dry_run=True, stop=None, humanize=None, seed=0):
    cfg = build_config({"detection": {"mode": "template"}, "dry_run": dry_run,
                        "stop": stop or {}, "humanize": humanize or {}})
    clock = FakeClock()
    control = Control()
    audit = Audit(tmp_path / "runs", session="test")
    bot = ShopBot(cfg, game, game, det, audit, Humanizer(cfg.humanize, random.Random(seed)),
                  sleep=clock.sleep, clock=clock, control=control)
    beeps = []
    runner = Runner(cfg, bot, control, clock=clock, beep=lambda: beeps.append(1))
    return runner, control, clock, beeps


def test_dry_run_loop_stops_at_max_refreshes_and_spends_nothing(det, tmp_path):
    game = FakeGame(det, BOTH)
    runner, *_ = setup(det, game, tmp_path, stop={"max_refreshes": 3})
    s = runner.run()
    assert "limite de refreshes" in s.reason and s.clean_stop
    assert s.ledger.refreshes == 3 and s.iterations == 4   # the shop after the last refresh is scanned too
    assert game.names().count("refresh_dialog_cancel") == 3
    assert s.ledger.dialogs_cancelled == 8                 # 2 targets × 4 scans
    assert not SPENDING & set(game.names())


def test_skystone_floor_counts_the_next_refresh(det, tmp_path):
    game = FakeGame(det, ["shop_top_no_targets", "shop_top_no_targets"])
    runner, *_ = setup(det, game, tmp_path, stop={"initial_skystones": 5005, "min_skystones": 5000})
    s = runner.run()
    assert s.ledger.refreshes == 1 and s.ledger.skystones == 5002
    assert "piso de skystones" in s.reason


def test_gold_floor_stops_before_opening_the_buy_dialog(det, tmp_path):
    game = FakeGame(det, BOTH)
    runner, *_ = setup(det, game, tmp_path, stop={"initial_gold": 5_200_000, "min_gold": 5_000_000})
    s = runner.run()
    assert "piso de gold" in s.reason and "Mystic" in s.reason
    assert not any(n.startswith("row_buy") for n in game.names())


def test_real_session_buys_refreshes_and_keeps_the_ledger(det, tmp_path):
    game = FakeGame(det, ["shop_covenant_available", "shop_top_no_targets"])
    game.after_buy = [load("notification_a")] * 3
    game.bought_segments = ["shop_covenant_bought", "shop_top_no_targets"]
    # New shop after the refresh: different items (its only target row is already 0/1).
    game.next_shops = [["shop_covenant_bought", "shop_top_no_targets"]]
    runner, *_ = setup(det, game, tmp_path, dry_run=False,
                       stop={"max_refreshes": 1, "initial_gold": 10_000_000, "initial_skystones": 10_000})
    s = runner.run()
    assert game.names() == ["row_buy:Covenant Bookmarks", "buy_dialog_buy", "refresh", "refresh_dialog_confirm"]
    assert s.ledger.bought == {"Covenant Bookmarks": 1}
    assert s.ledger.gold == 10_000_000 - 184_000 and s.ledger.skystones == 10_000 - 3
    assert s.iterations == 2 and "limite de refreshes" in s.reason
    text = "\n".join(format_summary(s, runner.cfg))
    assert "Covenant Bookmarks ×1 = 5 unidades" in text


def test_panic_with_buy_dialog_open_cancels_it_and_never_buys(det, tmp_path):
    game = FakeGame(det, ["shop_covenant_available", "shop_top_no_targets"])
    runner, control, *_ = setup(det, game, tmp_path, dry_run=False,
                                stop={"initial_gold": 10_000_000, "initial_skystones": 10_000})
    game.on_state = lambda st: control.request_stop("F12") if st == "buy_dialog" else None
    s = runner.run()
    assert "parada manual" in s.reason and s.clean_stop
    assert game.names() == ["row_buy:Covenant Bookmarks", "buy_dialog_cancel"]
    assert game.state == "shop"


def test_panic_with_refresh_dialog_open_cancels_it(det, tmp_path):
    game = FakeGame(det, ["shop_top_no_targets", "shop_top_no_targets"])
    runner, control, *_ = setup(det, game, tmp_path, dry_run=False,
                                stop={"initial_gold": 10_000_000, "initial_skystones": 10_000})
    game.on_state = lambda st: control.request_stop("F12") if st == "refresh_dialog" else None
    s = runner.run()
    assert game.names() == ["refresh", "refresh_dialog_cancel"]
    assert s.ledger.refreshes == 0 and "parada manual" in s.reason


def test_pause_blocks_actions_until_resumed(det, tmp_path):
    game = FakeGame(det, ["shop_top_no_targets", "shop_top_no_targets"])
    runner, control, clock, _ = setup(det, game, tmp_path)
    bot = runner.bot
    calls = []

    def sleep(dt):
        calls.append(dt)
        clock.sleep(dt)
        if len(calls) == 5:
            control.toggle_pause()  # resume
    bot.sleep = sleep
    control.toggle_pause()
    bot.checkpoint()
    assert len(calls) == 5 and not control.paused


def test_unexpected_screen_stops_with_alert(det, tmp_path):
    game = FakeGame(det, ["shop_top_no_targets", "shop_top_no_targets"])
    game.state = "refresh_dialog"  # e.g. a popup the bot didn't open
    runner, _, _, beeps = setup(det, game, tmp_path)
    s = runner.run()
    assert not s.clean_stop and "tela inesperada" in s.reason
    assert beeps == [1]
    assert game.clicks == []


def test_long_break_and_minimum_time_per_refresh(det, tmp_path):
    game = FakeGame(det, ["shop_top_no_targets", "shop_top_no_targets"])
    runner, _, clock, _ = setup(det, game, tmp_path, stop={"max_refreshes": 3},
                                humanize={"long_break_every": [2, 2], "long_break_s": [100, 100],
                                          "min_seconds_per_refresh": 30.0})
    s = runner.run()
    assert s.ledger.refreshes == 3
    assert clock.now >= 100 + 3 * 30
    csv_text = (runner.bot.audit.dir / "events.csv").read_text(encoding="utf-8")
    assert csv_text.count("long_break") == 1
    runner.bot.audit.close()


def test_unconfirmed_purchase_stops_the_session(det, tmp_path):
    game = FakeGame(det, ["shop_covenant_available", "shop_top_no_targets"])
    game.after_buy = []  # the purchase silently fails: the row stays 1/1
    runner, *_ = setup(det, game, tmp_path, dry_run=False,
                       stop={"initial_gold": 10_000_000, "initial_skystones": 10_000})
    s = runner.run()
    assert "não confirmada" in s.reason
    assert "refresh" not in game.names()


def test_purchase_is_counted_even_if_the_scan_fails_afterwards_and_report_is_written(det, tmp_path):
    """Live bug: a Mystic was bought, then the scan stopped on an error and the summary missed it."""
    game = FakeGame(det, ["shop_covenant_available", "shop_top_no_targets"])
    game.after_buy = [load("notification_a")] * 3
    game.bought_segments = ["shop_covenant_bought", "shop_top_no_targets"]
    runner, *_ = setup(det, game, tmp_path, dry_run=False,
                       stop={"initial_gold": 10_000_000, "initial_skystones": 10_000})
    game.on_state = lambda st: setattr(game, "lose_wheel", 100) if st == "shop" and game.override else None
    s = runner.run()
    assert not s.clean_stop and "não rolou" in s.reason
    assert s.ledger.bought == {"Covenant Bookmarks": 1} and s.ledger.gold == 10_000_000 - 184_000
    report = Path(s.debug_report)
    for name in ("LEIA-ME.txt", "report.json", "log_recente.txt", "ultimo_frame_anotado.png"):
        assert (report / name).exists(), name
    assert list(report.glob("frame_*.png"))
    readme = (report / "LEIA-ME.txt").read_text(encoding="utf-8")
    assert "wheel" in readme and "medido" in readme          # actions and scroll measurements are there
    assert "RELATÓRIO DE ERRO" in "\n".join(format_summary(s, runner.cfg))
    runner.bot.audit.close()


def test_still_notification_lookalike_does_not_freeze_the_bot(det, tmp_path):
    """Something that looks like a notification but never moves is not one: carry on after a few seconds."""
    game = FakeGame(det, ["shop_top_no_targets", "shop_top_no_targets"])
    game.override = [load("notification_b")] * 200   # perfectly still "notification"
    runner, *_ = setup(det, game, tmp_path)
    frame = runner.bot.settled_shop()
    assert frame is not None
    csv_text = (runner.bot.audit.dir / "events.csv").read_text(encoding="utf-8")
    assert "notification_ignored" in csv_text
    runner.bot.audit.close()


def test_long_breaks_default_to_10_to_30_seconds():
    cfg = build_config()
    assert cfg.humanize.long_break_s == [10, 30]


def test_without_floors_only_max_refreshes_stops(det, tmp_path):
    game = FakeGame(det, ["shop_top_no_targets", "shop_top_no_targets"])
    runner, *_ = setup(det, game, tmp_path, stop={"max_refreshes": 2, "initial_skystones": 4,
                                                  "initial_gold": 0, "min_skystones": None, "min_gold": None})
    assert runner.refresh_blocker() is None
    runner.ledger.refreshes = 2
    assert "limite de refreshes" in runner.refresh_blocker()


def test_on_status_reports_each_iteration_and_the_final_numbers(det, tmp_path):
    game = FakeGame(det, BOTH)
    runner, *_ = setup(det, game, tmp_path, stop={"max_refreshes": 2})
    seen = []
    runner.on_status = seen.append
    s = runner.run()
    assert [st.iteration for st in seen] == [1, 2, 3, 3]
    assert seen[-1].refreshes == s.ledger.refreshes == 2 and seen[-1].dry_run
    assert seen[-1].dialogs_cancelled == s.ledger.dialogs_cancelled


def test_on_status_failure_does_not_stop_the_bot(det, tmp_path):
    game = FakeGame(det, BOTH)
    runner, *_ = setup(det, game, tmp_path, stop={"max_refreshes": 1})
    runner.on_status = lambda st: 1 / 0
    s = runner.run()
    assert s.clean_stop and s.ledger.refreshes == 1
