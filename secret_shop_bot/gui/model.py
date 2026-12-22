"""The interface's rules, without any window: reading the form, building the session config, deciding what can run."""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path

from secret_shop_bot.session import FAIL, CheckItem, Preflight, missing_floors

# A failure in these checks means the run can't work. Others (floors, dry-run) are only warnings.
REQUIRED_FOR_TEST = ("deps", "window", "size", "capture", "screen")
REQUIRED_FOR_REAL = REQUIRED_FOR_TEST + ("balance", "hotkeys")


class FormError(ValueError):
    pass


@dataclass
class FormValues:
    test_refreshes: int
    real_refreshes: int | None
    min_skystones: int | None
    min_gold: int | None
    targets: list[str] = field(default_factory=list)
    input_backend: str = "postmessage"
    gold: int | None = None          # typed by hand; None = read from the screen
    skystones: int | None = None


def parse_int(text: str, label: str, *, required: bool, minimum: int = 0) -> int | None:
    t = (text or "").strip().replace(".", "").replace(",", "").replace(" ", "")
    if not t:
        if required:
            raise FormError(f"{label}: preencha este campo")
        return None
    if not t.isdigit() or int(t) < minimum:
        raise FormError(f"{label}: digite um número inteiro" + (f" a partir de {minimum}" if minimum else ""))
    return int(t)


BACKENDS = {"postmessage": "Direto na janela (padrão)", "mouse_borrow": "Usando o mouse por um instante"}


def form_from(raw: dict) -> FormValues:
    """The form as the page sends it (strings, a list of checked target names, a backend key)."""
    g = lambda key: str(raw.get(key) or "")  # noqa: E731
    backend = raw.get("backend") if raw.get("backend") in BACKENDS else "postmessage"
    return FormValues(
        test_refreshes=parse_int(g("test_refreshes"), "Refreshes no teste", required=True, minimum=1),
        real_refreshes=parse_int(g("real_refreshes"), "Refreshes no modo real", required=False, minimum=1),
        min_skystones=parse_int(g("min_skystones"), "Piso de skystones", required=False),
        min_gold=parse_int(g("min_gold"), "Piso de gold", required=False),
        targets=[str(n) for n in raw.get("targets") or []],
        input_backend=backend,
        gold=parse_int(g("gold"), "Gold atual", required=False),
        skystones=parse_int(g("skystones"), "Skystones atuais", required=False),
    )


def effective_config(base, values: FormValues, dry_run: bool):
    """A copy of the loaded config with the form applied, for one run (or one verification)."""
    cfg = copy.deepcopy(base)
    cfg.dry_run = dry_run
    cfg.detection.mode = "template"  # the only detector shipped; the .bat files force it too
    cfg.input.backend = values.input_backend
    cfg.stop.min_skystones = values.min_skystones
    cfg.stop.min_gold = values.min_gold
    cfg.stop.max_refreshes = values.test_refreshes if dry_run else values.real_refreshes
    chosen = [t for t in cfg.targets if t.name in values.targets]
    if not chosen:
        raise FormError("Marque pelo menos um item para comprar")
    cfg.targets = chosen
    return cfg


def run_blockers(pf: Preflight, real: bool) -> list[CheckItem]:
    """Failed checks that stop this kind of run, in the order they were checked."""
    if pf.blocked:
        return [pf.blocked]
    keys = REQUIRED_FOR_REAL if real else REQUIRED_FOR_TEST
    return [c for c in pf.checks if c.status == FAIL and c.key in keys]


def confirm_lines(cfg, sources: dict[str, str]) -> list[str]:
    """What the real-mode confirmation shows."""
    s = cfg.stop
    lines = [
        f"Saldo agora: gold {money(s.initial_gold)} ({sources.get('gold', 'config')}) · "
        f"skystones {money(s.initial_skystones)} ({sources.get('skystones', 'config')})",
        f"Refreshes: {s.max_refreshes} (até {money(s.max_refreshes * s.refresh_cost)} skystones)",
    ]
    floors = [f"skystones abaixo de {money(s.min_skystones)}" if s.min_skystones is not None else "",
              f"gold abaixo de {money(s.min_gold)}" if s.min_gold is not None else ""]
    if any(floors):
        lines.append("Para antes de deixar " + " ou ".join(f for f in floors if f))
    for name in missing_floors(s):
        lines.append(f"ATENÇÃO: sem piso de {name}, o bot pode gastar até acabar")
    lines.append("Compra: " + "; ".join(f"{t.name} ({money(t.expected_price)} gold)" for t in cfg.targets))
    lines.append(f"Parar a qualquer momento: botão Parar ou {s.panic_key}")
    return lines


def money(v: int | None) -> str:
    return "?" if v is None else f"{v:,}".replace(",", ".")


def hms(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:d}h{s % 3600 // 60:02d}m{s % 60:02d}s"


# --- "Salvar como padrão" ---------------------------------------------------------------------
PREFS_FILE = "interface.json"   # interface-only choices, next to config.yaml


def config_updates(values: FormValues) -> dict[tuple[str, str], object]:
    """What goes to config.yaml: values the command line uses too. The typed balance is per session only."""
    return {("stop", "max_refreshes"): values.real_refreshes,
            ("stop", "min_skystones"): values.min_skystones,
            ("stop", "min_gold"): values.min_gold,
            ("input", "backend"): values.input_backend}


def prefs_from(values: FormValues) -> dict:
    return {"test_refreshes": values.test_refreshes, "targets": list(values.targets)}


def prefs_path(config_path: str | Path) -> Path:
    return Path(config_path).with_name(PREFS_FILE)


def load_prefs(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out = {}
    if isinstance(data.get("test_refreshes"), int) and data["test_refreshes"] > 0:
        out["test_refreshes"] = data["test_refreshes"]
    if isinstance(data.get("targets"), list) and all(isinstance(n, str) for n in data["targets"]):
        out["targets"] = data["targets"]
    return out


def save_prefs(path: Path, prefs: dict) -> None:
    path.write_text(json.dumps(prefs, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
