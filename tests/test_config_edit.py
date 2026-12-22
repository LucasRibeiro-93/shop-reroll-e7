"""config_edit: change a few values in config.yaml keeping everything else byte for byte."""
from pathlib import Path

import pytest

from secret_shop_bot.config import ConfigError, load_config
from secret_shop_bot.config_edit import format_value, save_values, set_values

REPO_CONFIG = Path(__file__).parent.parent / "config.example.yaml"

SAMPLE = """# topo
input:
  backend: postmessage        # comentário alinhado
  scroll_method: wheel

stop:
  # max_refreshes: comentário que parece chave
  max_refreshes:
  min_skystones: 3000   # piso
  min_gold: 2000000
  panic_key: "Ctrl+F12"  # com # dentro? não

dry_run: false
"""


def test_replaces_values_and_keeps_comments_and_alignment():
    out = set_values(SAMPLE, {("stop", "max_refreshes"): 200, ("stop", "min_skystones"): None,
                              ("input", "backend"): "mouse_borrow"})
    lines = out.splitlines()
    assert "  backend: mouse_borrow       # comentário alinhado" in lines
    assert "  max_refreshes: 200" in lines
    assert "  min_skystones:        # piso" in lines
    assert "  # max_refreshes: comentário que parece chave" in lines
    changed = {i for i, (a, b) in enumerate(zip(SAMPLE.splitlines(), lines)) if a != b}
    assert len(changed) == 3 and len(lines) == len(SAMPLE.splitlines())


def test_quoted_value_with_hash_and_missing_key_and_section():
    out = set_values(SAMPLE, {("stop", "panic_key"): "Ctrl+F10", ("stop", "pause_key"): "Ctrl+F9",
                              ("audit", "runs_dir"): "C:/meus runs"})
    assert '  panic_key: Ctrl+F10    # com # dentro? não' in out.splitlines()
    stop_block = out.split("stop:")[1].split("dry_run")[0]
    assert "  pause_key: Ctrl+F9" in stop_block
    assert out.rstrip().endswith('audit:\n  runs_dir: "C:/meus runs"')


def test_crlf_is_preserved():
    crlf = SAMPLE.replace("\n", "\r\n")
    out = set_values(crlf, {("stop", "min_gold"): 5})
    assert out.count("\r\n") == crlf.count("\r\n") and "\n" not in out.replace("\r\n", "")


@pytest.mark.parametrize("value,text", [(None, ""), (12, "12"), (True, "true"), ("mouse_borrow", "mouse_borrow"),
                                        ("yes", '"yes"'), ("a b", '"a b"')])
def test_format_value(value, text):
    assert format_value(value) == text


def test_save_values_on_the_real_config_keeps_a_backup_and_loads(tmp_path):
    path = tmp_path / "config.yaml"
    original = REPO_CONFIG.read_bytes()
    path.write_bytes(original)
    save_values(path, {("stop", "max_refreshes"): 120, ("stop", "min_gold"): None, ("input", "backend"): "mouse_borrow"})
    cfg = load_config(path)
    assert (cfg.stop.max_refreshes, cfg.stop.min_gold, cfg.input.backend) == (120, None, "mouse_borrow")
    assert cfg.stop.min_skystones == load_config(REPO_CONFIG).stop.min_skystones
    assert (tmp_path / "config.yaml.bak").read_bytes() == original
    old, new = original.decode().splitlines(), path.read_text(encoding="utf-8").splitlines()
    assert len(old) == len(new) and sum(a != b for a, b in zip(old, new)) == 3


def test_invalid_result_leaves_the_file_untouched(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(SAMPLE, encoding="utf-8")
    with pytest.raises(ConfigError):
        save_values(path, {("stop", "min_gold"): "muito"})
    assert path.read_text(encoding="utf-8") == SAMPLE
    assert not (tmp_path / "config.yaml.tmp").exists() and not (tmp_path / "config.yaml.bak").exists()


def test_bom_is_preserved(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_bytes(b"\xef\xbb\xbf" + SAMPLE.encode())
    save_values(path, {("stop", "min_gold"): 7})
    assert path.read_bytes().startswith(b"\xef\xbb\xbf") and load_config(path).stop.min_gold == 7
