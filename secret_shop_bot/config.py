"""Load and validate config.yaml.

Values missing from the file fall back to DEFAULTS. Dicts are merged key by key;
lists (e.g. ``targets``, ranges) are replaced as a whole. Unknown keys are an
error so typos don't silently fall back to a default.
"""
from __future__ import annotations

import copy
from pathlib import Path
from types import SimpleNamespace
from typing import Any

DEFAULTS: dict[str, Any] = {
    "window": {
        "title": "Epic Seven",
        "title_match": "exact",
        "client_size": [1280, 720],
        "auto_resize": True,
    },
    "capture": {
        "backend": "printwindow",
        "black_threshold": 8.0,
    },
    "input": {
        "backend": "postmessage",
        "scroll_method": "wheel",
        "wheel_px_per_notch": 70,
        "borrow_idle_ms": 1500,
    },
    "detection": {
        "mode": "hybrid",
        "hybrid_strategy": "confirm",
        "template_threshold": 0.88,
        "ocr_engine": "rapidocr",
        "ocr_similarity": 0.85,
        "tesseract_cmd": None,
    },
    "targets": [
        {"name": "Covenant Bookmarks", "template": "covenant_icon.png", "expected_price": 184000, "quantity": 5},
        {"name": "Mystic Medals", "template": "mystic_icon.png", "expected_price": 280000, "quantity": 50},
    ],
    "humanize": {
        "iteration_delay_s": [1.5, 3.5],
        "iteration_tail_chance": 0.05,
        "action_delay_median_ms": 450,
        "action_delay_sigma": 0.45,
        "action_delay_max_ms": 5000,
        "click_hold_ms": [60, 140],
        "click_area_fraction": 0.6,
        "long_break_every": [25, 60],
        "long_break_s": [10, 30],
        "hesitation_chance": 0.05,
        "min_seconds_per_refresh": 4.0,
    },
    "stop": {
        "max_refreshes": None,   # vazio = perguntado ao iniciar (ou --max-refreshes)
        "min_skystones": None,   # vazio = sem piso (o bot avisa ao iniciar)
        "min_gold": None,
        "panic_key": "Ctrl+F12",
        "pause_key": "Ctrl+F11",
        "unexpected_screen_retries": 3,
        "refresh_cost": 3,
        "initial_skystones": None,
        "initial_gold": None,
    },
    "audit": {
        "runs_dir": "runs",
        "save_purchases": True,
        "save_every_shop": True,
        "shop_jpeg_quality": 70,
    },
    "dry_run": False,
}

ENUMS: dict[tuple[str, str], set[str]] = {
    ("window", "title_match"): {"exact", "contains"},
    ("capture", "backend"): {"printwindow", "wgc", "mss"},
    ("input", "backend"): {"postmessage", "mouse_borrow"},
    ("input", "scroll_method"): {"wheel", "drag"},
    ("detection", "mode"): {"template", "ocr", "hybrid"},
    ("detection", "hybrid_strategy"): {"confirm", "either"},
    ("detection", "ocr_engine"): {"rapidocr", "tesseract"},
}

RANGES = [
    ("humanize", "iteration_delay_s"),
    ("humanize", "click_hold_ms"),
    ("humanize", "long_break_every"),
    ("humanize", "long_break_s"),
]

FRACTIONS = [
    ("detection", "template_threshold"),
    ("detection", "ocr_similarity"),
    ("humanize", "iteration_tail_chance"),
    ("humanize", "click_area_fraction"),
    ("humanize", "hesitation_chance"),
]

TARGET_KEYS = {"name", "template", "expected_price", "quantity", "aliases"}


class ConfigError(ValueError):
    pass


def _merge(base: dict, override: dict, path: str = "") -> dict:
    out = copy.deepcopy(base)
    for key, value in override.items():
        where = f"{path}{key}"
        if key not in base:
            raise ConfigError(f"chave desconhecida no config: '{where}'")
        if isinstance(base[key], dict):
            if not isinstance(value, dict):
                raise ConfigError(f"'{where}' deve ser uma seção (mapa)")
            out[key] = _merge(base[key], value, where + ".")
        else:
            out[key] = value
    return out


def _to_ns(value: Any) -> Any:
    if isinstance(value, dict):
        return SimpleNamespace(**{k: _to_ns(v) for k, v in value.items()})
    if isinstance(value, list):
        return [_to_ns(v) for v in value]
    return value


def validate(cfg: dict) -> None:
    for (section, key), allowed in ENUMS.items():
        value = cfg[section][key]
        if value not in allowed:
            raise ConfigError(f"{section}.{key} = {value!r}; valores válidos: {', '.join(sorted(allowed))}")

    size = cfg["window"]["client_size"]
    if not (isinstance(size, list) and len(size) == 2 and all(isinstance(v, int) and v > 0 for v in size)):
        raise ConfigError("window.client_size deve ser [largura, altura] com inteiros positivos")

    for section, key in RANGES:
        r = cfg[section][key]
        if not (isinstance(r, list) and len(r) == 2 and all(isinstance(v, (int, float)) for v in r) and 0 <= r[0] <= r[1]):
            raise ConfigError(f"{section}.{key} deve ser [mínimo, máximo] com 0 <= mínimo <= máximo")

    for section, key in FRACTIONS:
        v = cfg[section][key]
        if not (isinstance(v, (int, float)) and 0 <= v <= 1):
            raise ConfigError(f"{section}.{key} deve estar entre 0 e 1")

    targets = cfg["targets"]
    if not isinstance(targets, list) or not targets:
        raise ConfigError("targets deve ter pelo menos um item")
    for i, t in enumerate(targets):
        if not isinstance(t, dict) or not t.get("name"):
            raise ConfigError(f"targets[{i}] precisa de 'name'")
        unknown = set(t) - TARGET_KEYS
        if unknown:
            raise ConfigError(f"targets[{i}] tem chaves desconhecidas: {', '.join(sorted(unknown))}")

    for key in ("max_refreshes", "min_skystones", "min_gold", "initial_gold", "initial_skystones"):
        v = cfg["stop"][key]
        if v is not None and (not isinstance(v, int) or v < 0):
            raise ConfigError(f"stop.{key} deve ser um inteiro >= 0 (ou vazio)")


def build_config(override: dict | None = None) -> SimpleNamespace:
    merged = _merge(DEFAULTS, override or {})
    validate(merged)
    return _to_ns(merged)


EXAMPLE_NAME = "config.example.yaml"


def ensure_config(path: str | Path) -> bool:
    """Create config.yaml from config.example.yaml (same folder) when it doesn't exist yet. The release zip
    ships only the example, so unpacking a new version over the old folder keeps the user's settings.
    Returns True when the file was created."""
    import shutil

    path = Path(path)
    example = path.with_name(EXAMPLE_NAME)
    if path.exists() or path.name == EXAMPLE_NAME or not example.exists():
        return False
    shutil.copyfile(example, path)
    import logging
    logging.getLogger(__name__).info("config.yaml criado a partir de %s", EXAMPLE_NAME)
    return True


def load_config(path: str | Path = "config.yaml") -> SimpleNamespace:
    import yaml

    path = Path(path)
    ensure_config(path)
    if not path.exists():
        raise ConfigError(f"arquivo de config não encontrado: {path}")
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: o conteúdo deve ser um mapa YAML")
    return build_config(data)
