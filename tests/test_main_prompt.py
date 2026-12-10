from types import SimpleNamespace

from secret_shop_bot.main import ask_max_refreshes, missing_floors


def answers(*values):
    it = iter(values)
    return lambda prompt: next(it)


def test_ask_uses_typed_number():
    assert ask_max_refreshes(None, ask=answers("50")) == 50


def test_ask_enter_accepts_config_default():
    assert ask_max_refreshes(800, ask=answers("")) == 800


def test_ask_repeats_until_valid_and_requires_a_value_without_default():
    assert ask_max_refreshes(None, ask=answers("", "abc", "0", "-3", "12")) == 12


def test_missing_floors():
    assert missing_floors(SimpleNamespace(min_skystones=None, min_gold=2_000_000)) == ["skystones"]
    assert missing_floors(SimpleNamespace(min_skystones=0, min_gold=1)) == []
