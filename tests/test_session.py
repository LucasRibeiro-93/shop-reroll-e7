"""session.py: dry-run record, config fingerprint, preflight bookkeeping and the one-frame check."""
from types import SimpleNamespace

import pytest

from secret_shop_bot.config import build_config
from secret_shop_bot.runner import Ledger, Summary
from secret_shop_bot.session import (FAIL, OK, WARN, Preflight, config_fingerprint, last_dry_run,
                                     record_dry_run)


def cfg_in(tmp_path, **override):
    return build_config({"audit": {"runs_dir": str(tmp_path / "runs")}, **override})


def summary(dry_run=True, clean=True, refreshes=3):
    return Summary("limite", Ledger(gold=None, skystones=None, refreshes=refreshes), refreshes + 1, 10.0,
                   dry_run, clean)


def test_fingerprint_ignores_limits_and_balance_but_not_what_affects_the_bot(tmp_path):
    base = config_fingerprint(cfg_in(tmp_path))
    assert config_fingerprint(cfg_in(tmp_path, stop={"max_refreshes": 500, "min_gold": 1})) == base
    assert config_fingerprint(cfg_in(tmp_path, dry_run=True)) == base
    assert config_fingerprint(cfg_in(tmp_path, input={"backend": "mouse_borrow"})) != base
    assert config_fingerprint(cfg_in(tmp_path, detection={"template_threshold": 0.9})) != base


def test_clean_dry_run_is_remembered_for_the_same_config(tmp_path):
    cfg = cfg_in(tmp_path)
    assert last_dry_run(cfg) is None
    assert record_dry_run(cfg, summary())
    assert last_dry_run(cfg)
    assert last_dry_run(cfg_in(tmp_path, stop={"max_refreshes": 999})), "limits don't invalidate the test"
    assert last_dry_run(cfg_in(tmp_path, input={"backend": "mouse_borrow"})) is None


@pytest.mark.parametrize("s", [summary(dry_run=False), summary(clean=False), summary(refreshes=0)])
def test_only_clean_dry_runs_with_a_refresh_count(tmp_path, s):
    cfg = cfg_in(tmp_path)
    assert not record_dry_run(cfg, s)
    assert last_dry_run(cfg) is None


def test_corrupt_record_file_is_treated_as_no_dry_run(tmp_path):
    cfg = cfg_in(tmp_path)
    (tmp_path / "runs").mkdir()
    (tmp_path / "runs" / ".dry_run_ok.json").write_text("{not json", encoding="utf-8")
    assert last_dry_run(cfg) is None
    assert record_dry_run(cfg, summary()) and last_dry_run(cfg)


def test_preflight_status_helpers():
    pf = Preflight()
    pf.add("a", "A", OK)
    pf.add("b", "B", WARN)
    assert pf.ok and pf.blocked is None
    pf.add("c", "C", FAIL, "não abriu")
    assert not pf.ok and pf.blocked is None
    pf.add("d", "D", FAIL, blocking=True)
    assert pf.blocked.key == "d" and pf.get("b").status == WARN


def test_check_frame_finds_targets_and_annotates():
    pytest.importorskip("cv2")
    from fakegame import load
    from secret_shop_bot.session import check_frame
    from secret_shop_bot.vision.template import TemplateDetector

    det = TemplateDetector(build_config({"detection": {"mode": "template"}}))
    frame = load("shop_covenant_available")
    res = check_frame(det, frame)
    assert res.screen == "shop"
    assert any(d.name == "Covenant Bookmarks" and d.available for d in res.targets)
    assert res.annotated.shape == frame.shape and (res.annotated != frame).any()
