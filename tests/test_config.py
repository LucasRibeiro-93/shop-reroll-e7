from pathlib import Path

import pytest

from secret_shop_bot.config import ConfigError, build_config, load_config

ROOT = Path(__file__).resolve().parents[1]


def test_defaults_are_valid():
    cfg = build_config()
    assert cfg.detection.mode == "hybrid"
    assert cfg.window.client_size == [1280, 720]
    assert [t.name for t in cfg.targets] == ["Covenant Bookmarks", "Mystic Medals"]


def test_repo_config_yaml_loads():
    pytest.importorskip("yaml")
    cfg = load_config(ROOT / "config.yaml")
    assert cfg.capture.backend == "printwindow"
    assert cfg.humanize.click_hold_ms == [60, 140]  # filled from defaults


def test_partial_override_keeps_other_defaults():
    cfg = build_config({"detection": {"mode": "template"}})
    assert cfg.detection.mode == "template"
    assert cfg.detection.template_threshold == 0.88


def test_lists_are_replaced_not_merged():
    cfg = build_config({"targets": [{"name": "Mystic Medals"}]})
    assert [t.name for t in cfg.targets] == ["Mystic Medals"]


@pytest.mark.parametrize("override, fragment", [
    ({"detection": {"mode": "magic"}}, "detection.mode"),
    ({"detecton": {}}, "detecton"),
    ({"capture": {"backnd": "mss"}}, "capture.backnd"),
    ({"window": {"client_size": [1280]}}, "client_size"),
    ({"humanize": {"iteration_delay_s": [3, 1]}}, "iteration_delay_s"),
    ({"detection": {"template_threshold": 1.5}}, "template_threshold"),
    ({"targets": []}, "targets"),
    ({"targets": [{"name": "X", "price": 1}]}, "price"),
    ({"stop": {"max_refreshes": -1}}, "max_refreshes"),
])
def test_invalid_values_rejected(override, fragment):
    with pytest.raises(ConfigError, match=fragment):
        build_config(override)


def test_stop_limits_may_be_empty():
    cfg = build_config({"stop": {"max_refreshes": None, "min_skystones": None, "min_gold": None}})
    assert cfg.stop.min_skystones is None and cfg.stop.min_gold is None


@pytest.mark.parametrize("key", ["min_skystones", "min_gold"])
def test_stop_floors_must_be_non_negative_ints(key):
    with pytest.raises(ConfigError, match=key):
        build_config({"stop": {key: -5}})
