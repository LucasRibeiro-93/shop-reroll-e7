"""What a session does, without asking anything: shared by the command line (main.py) and the interface.

Nothing here reads from the keyboard or prints. Results come back as data (Preflight, CheckResult,
Summary) and progress goes to the "secret_shop_bot" logger and the on_status callback.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

import numpy as np

if TYPE_CHECKING:
    from secret_shop_bot.core.control import Control
    from secret_shop_bot.runner import Status, Summary

log = logging.getLogger("secret_shop_bot")

OK, WARN, FAIL = "ok", "warn", "fail"

# Sections that decide whether the bot works on this PC. Limits, floors and the balance don't: a dry-run
# done with 5 refreshes still validates a real run of 500.
FINGERPRINT_SECTIONS = ("window", "capture", "input", "detection", "targets")
DRY_RUN_RECORD = ".dry_run_ok.json"


class SessionError(RuntimeError):
    """The session could not start (detector or hotkeys unavailable). Nothing was clicked."""


# --- checks -----------------------------------------------------------------------------
@dataclass
class CheckItem:
    key: str
    label: str           # what was checked, in plain words
    status: str          # ok | warn | fail
    message: str = ""
    hint: str = ""       # what to do about it
    blocking: bool = False  # a failure that stops every later step (nothing else can be checked)


@dataclass
class Preflight:
    checks: list[CheckItem] = field(default_factory=list)
    win: Any = None
    frame: np.ndarray | None = None
    reader: Any = None             # BalanceReader, or None when unavailable
    detector: Any = None
    balance: Any = None            # Balance read on screen, or None
    balance_sources: dict[str, str] = field(default_factory=dict)

    def add(self, key: str, label: str, status: str, message: str = "", hint: str = "",
            blocking: bool = False) -> CheckItem:
        item = CheckItem(key, label, status, message, hint, blocking)
        self.checks.append(item)
        return item

    def get(self, key: str) -> CheckItem | None:
        return next((c for c in self.checks if c.key == key), None)

    @property
    def blocked(self) -> CheckItem | None:
        """The failure that stopped the checks, if any."""
        return next((c for c in self.checks if c.status == FAIL and c.blocking), None)

    @property
    def ok(self) -> bool:
        return all(c.status != FAIL for c in self.checks)


def missing_floors(stop) -> list[str]:
    return [name for name, v in (("skystones", stop.min_skystones), ("gold", stop.min_gold)) if v is None]


def make_balance_reader():
    """Reader of gold/skystones in the top bar, or None (with a warning) if it can't be loaded."""
    try:
        from secret_shop_bot.vision.balance import BalanceReader
        return BalanceReader()
    except (ImportError, FileNotFoundError) as e:
        log.warning("leitura do saldo na tela indisponível (%s); usando stop.initial_* do config", e)
        return None


def apply_balance(cfg, balance, gold_arg: int | None, sky_arg: int | None) -> dict[str, str]:
    """Fill stop.initial_gold / stop.initial_skystones. Priority: --gold/--skystones, then the value read on
    screen, then config.yaml. Returns where each value came from."""
    if balance:
        log.info("saldo lido na tela: gold %s | skystones %s", f"{balance.gold:,}", f"{balance.skystones:,}")
    else:
        log.warning("não consegui ler o saldo no topo da tela (o jogo está no Secret Shop, sem diálogo aberto?)")
    sources = {}
    for key, arg, seen in (("gold", gold_arg, balance.gold if balance else None),
                           ("skystones", sky_arg, balance.skystones if balance else None)):
        attr = f"initial_{key}"
        if arg is not None:
            value, src = arg, f"--{key}"
        elif seen is not None:
            value, src = seen, "lido na tela"
        else:
            value, src = getattr(cfg.stop, attr), "config.yaml"
        if seen is not None and value != seen:
            log.warning("%s: usando %s (%s), mas a tela mostra %s", key, src, f"{value:,}", f"{seen:,}")
        setattr(cfg.stop, attr, value)
        sources[key] = src
    return sources


def open_game(cfg) -> tuple[Any, np.ndarray]:
    """Find the game window, fix its size and grab one frame. Raises WindowError / CaptureError."""
    from secret_shop_bot.core.capture import CaptureError, create_capturer
    from secret_shop_bot.core.imageutil import is_black
    from secret_shop_bot.core.window import ensure_client_size, find_window

    win = find_window(cfg.window.title, cfg.window.title_match)
    ensure_client_size(win, tuple(cfg.window.client_size), cfg.window.auto_resize)
    with create_capturer(cfg.capture.backend, win) as cap:
        frame = cap.grab()
    if is_black(frame, cfg.capture.black_threshold):
        raise CaptureError(f"a captura com '{cfg.capture.backend}' veio preta/vazia")
    return win, frame


def preflight(cfg, gold: int | None = None, skystones: int | None = None) -> Preflight:
    """Everything that can be checked without clicking: dependencies, window, capture, screen, balance,
    hotkeys, floors and whether a dry-run already validated this configuration. Fills
    cfg.stop.initial_gold / initial_skystones as a side effect (see apply_balance)."""
    from secret_shop_bot.core import win32
    from secret_shop_bot.core.capture import CaptureError, create_capturer
    from secret_shop_bot.core.imageutil import is_black
    from secret_shop_bot.core.window import WindowError, ensure_client_size, find_window
    from secret_shop_bot.vision.base import DependencyError, check_dependencies, create_detector

    pf = Preflight()
    log.debug("DPI awareness: %s", win32.enable_dpi_awareness())

    try:
        check_dependencies(cfg.detection)
        pf.detector = create_detector(cfg)
        pf.add("deps", "Componentes instalados", OK, f"detecção: {cfg.detection.mode}")
    except (DependencyError, NotImplementedError) as e:
        pf.add("deps", "Componentes instalados", FAIL, str(e),
               "Rode de novo o arquivo .bat: ele instala o que falta (precisa de internet)", blocking=True)
        return pf

    try:
        pf.win = find_window(cfg.window.title, cfg.window.title_match)
        pf.add("window", "Janela do jogo encontrada", OK, f"'{pf.win.title}'")
    except WindowError as e:
        pf.add("window", "Janela do jogo encontrada", FAIL, str(e),
               "Abra o Epic Seven no PC. Se o título da janela for outro, ajuste window.title no config",
               blocking=True)
        return pf

    dpi = win32.window_dpi(pf.win.hwnd)
    if dpi is None or dpi == 96:
        pf.add("scale", "Escala do Windows em 100%", OK, "100%" if dpi else "não verificável neste Windows")
    else:
        pf.add("scale", "Escala do Windows em 100%", WARN, f"a escala do monitor do jogo é {dpi * 100 // 96}%",
               "Configurações → Sistema → Tela → Escala: 100%. Com outra escala a detecção pode falhar")

    try:
        ensure_client_size(pf.win, tuple(cfg.window.client_size), cfg.window.auto_resize)
        w, h = pf.win.client_size()
        pf.add("size", "Tamanho da área do jogo", OK, f"{w}×{h}")
    except WindowError as e:
        pf.add("size", "Tamanho da área do jogo", FAIL, str(e),
               "Deixe o jogo em modo janela e não minimizado (pode ficar atrás de outras janelas)", blocking=True)
        return pf

    pf.reader = make_balance_reader()
    try:
        with create_capturer(cfg.capture.backend, pf.win) as cap:
            pf.frame = cap.grab()
            for attempt in range(3 if pf.reader else 0):  # the top bar can be mid-animation: try a few frames
                if attempt:
                    time.sleep(0.4)
                    pf.frame = cap.grab()
                pf.balance = pf.reader.read(pf.frame)
                if pf.balance:
                    break
    except CaptureError as e:
        pf.add("capture", "Captura da tela do jogo", FAIL, str(e),
               "Deixe o jogo não minimizado. Se continuar, troque capture.backend no config", blocking=True)
        return pf
    if is_black(pf.frame, cfg.capture.black_threshold):
        pf.add("capture", "Captura da tela do jogo", FAIL, f"a imagem capturada com '{cfg.capture.backend}' veio preta",
               "O jogo está minimizado? Ele pode ficar atrás de outras janelas, mas não minimizado", blocking=True)
        return pf
    pf.add("capture", "Captura da tela do jogo", OK, f"{cfg.capture.backend}")

    kind = pf.detector.screen_kind(pf.frame)
    if kind == "shop":
        pf.add("screen", "Jogo na tela do Secret Shop", OK)
    else:
        names = {"buy_dialog": "diálogo de compra aberto", "refresh_dialog": "diálogo de refresh aberto",
                 "unknown": "tela não reconhecida"}
        pf.add("screen", "Jogo na tela do Secret Shop", FAIL, names.get(kind, kind),
               "Abra o Secret Shop e feche qualquer diálogo. O jogo precisa estar em inglês")

    pf.balance_sources = apply_balance(cfg, pf.balance, gold, skystones)
    s = cfg.stop
    if s.initial_gold is not None and s.initial_skystones is not None:
        status = OK if pf.balance else WARN
        pf.add("balance", "Saldo lido", status,
               f"gold {s.initial_gold:,} ({pf.balance_sources['gold']}) | "
               f"skystones {s.initial_skystones:,} ({pf.balance_sources['skystones']})",
               "" if pf.balance else "Não consegui ler o saldo na tela; confira se os valores acima estão certos")
    else:
        pf.add("balance", "Saldo lido", FAIL, "não consegui ler gold e skystones no topo da tela",
               "Deixe o Secret Shop aberto sem diálogo, ou informe o saldo à mão. O modo real precisa dele")

    pf.checks.append(check_hotkeys(cfg))

    missing = missing_floors(cfg.stop)
    if missing:
        pf.add("floors", "Pisos de saldo", WARN, f"sem piso de {' e '.join(missing)}",
               "Sem piso o bot pode gastar até acabar; ele só para pelo número de refreshes")
    else:
        pf.add("floors", "Pisos de saldo", OK,
               f"skystones >= {cfg.stop.min_skystones:,} | gold >= {cfg.stop.min_gold:,}")

    when = last_dry_run(cfg)
    if when:
        pf.add("dry_run", "Teste sem gastar (dry-run)", OK, f"feito com esta configuração em {when}")
    else:
        pf.add("dry_run", "Teste sem gastar (dry-run)", WARN, "ainda não feito com esta configuração",
               "Recomendado antes do modo real: roda o loop inteiro e cancela compras e refreshes")
    return pf


def check_hotkeys(cfg) -> CheckItem:
    """Register the panic/pause keys and release them right away."""
    from secret_shop_bot.core.hotkey import HotkeyError, HotkeyListener

    keys = f"{cfg.stop.panic_key} = parar, {cfg.stop.pause_key} = pausar"
    listener = HotkeyListener({cfg.stop.panic_key: lambda: None, cfg.stop.pause_key: lambda: None})
    try:
        listener.start()  # on failure start() already released whatever it had registered
    except HotkeyError as e:
        return CheckItem("hotkeys", "Teclas de parar e pausar", FAIL, str(e),
                         "Feche o programa que usa essas teclas ou troque stop.panic_key/pause_key no config. "
                         "O modo real não roda sem elas")
    listener.stop()
    return CheckItem("hotkeys", "Teclas de parar e pausar", OK, keys)


# --- one-frame check ----------------------------------------------------------------------
@dataclass
class CheckResult:
    screen: str
    notification: bool | None = None
    targets: list = field(default_factory=list)       # Detection
    dialog_item: tuple[str | None, float] | None = None
    annotated: np.ndarray | None = None               # BGR, same size as the frame


def check_frame(detector, frame: np.ndarray) -> CheckResult:
    """What the detector sees in one frame, with an annotated copy. Never clicks."""
    from PIL import Image, ImageDraw

    res = CheckResult(screen=detector.screen_kind(frame))
    img = Image.fromarray(np.ascontiguousarray(frame[:, :, ::-1]))
    draw = ImageDraw.Draw(img)
    if res.screen == "shop":
        res.notification = detector.notification_visible(frame)
        res.targets = detector.find_targets(frame)
        for d in res.targets:
            x, y, w, h = d.box
            color = (0, 255, 0) if d.available else (160, 160, 160)
            draw.rectangle((x, y, x + w, y + h), outline=color, width=3)
            if d.buy_box:
                bx, by, bw, bh = d.buy_box
                draw.rectangle((bx, by, bx + bw, by + bh), outline=(255, 255, 0), width=2)
            draw.text((x + 4, y + 4), f"{d.name} {d.confidence_template or 0:.2f}", fill=color)
    elif res.screen == "buy_dialog":
        res.dialog_item = detector.dialog_item(frame)
    res.annotated = np.asarray(img)[:, :, ::-1].copy()
    return res


def log_check(res: CheckResult) -> None:
    log.info("tela: %s", res.screen)
    if res.screen == "shop":
        log.info("notificação de compra visível: %s", res.notification)
        if not res.targets:
            log.info("nenhum alvo visível nesta parte da lista")
        for d in res.targets:
            state = "DISPONÍVEL (1/1)" if d.available else "comprado (0/1)"
            log.info("alvo: %-20s %s  confiança=%.3f  botão Buy=%s", d.name, state, d.confidence_template or 0,
                     d.buy_box)
    elif res.dialog_item is not None:
        item, score = res.dialog_item
        log.info("item no diálogo de compra: %s (%.3f)", item or "não reconhecido", score)


# --- dry-run record -------------------------------------------------------------------------
def config_fingerprint(cfg) -> str:
    from secret_shop_bot.core.debug_report import to_plain

    data = {k: to_plain(getattr(cfg, k)) for k in FINGERPRINT_SECTIONS}
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _record_path(cfg) -> Path:
    return Path(cfg.audit.runs_dir) / DRY_RUN_RECORD


def _read_records(cfg) -> dict[str, str]:
    try:
        data = json.loads(_record_path(cfg).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def last_dry_run(cfg) -> str | None:
    """When a clean dry-run last ran with this configuration ('AAAA-MM-DD HH:MM'), or None."""
    return _read_records(cfg).get(config_fingerprint(cfg))


def record_dry_run(cfg, summary: Summary) -> bool:
    """Remember a dry-run that ended cleanly after at least one refresh. Returns whether it counted."""
    if not (summary.dry_run and summary.clean_stop and summary.ledger.refreshes >= 1):
        return False
    records = _read_records(cfg)
    records[config_fingerprint(cfg)] = time.strftime("%Y-%m-%d %H:%M")
    path = _record_path(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(records, indent=2), encoding="utf-8")
    return True


# --- the session ------------------------------------------------------------------------------
def run_session(cfg, win, *, control: Control | None = None, reader=None, detector=None,
                dialog_test: bool = False, on_status: Callable[[Status], None] | None = None) -> Summary:
    """The refresh loop. In dry-run nothing is spent: dialogs open and are cancelled.

    control: pass one to stop/pause from outside (the interface); the panic/pause keys use it too.
    Raises SessionError when it can't start; otherwise returns the Summary (session_dir filled in).
    """
    from secret_shop_bot.core.audit import Audit
    from secret_shop_bot.core.capture import create_capturer
    from secret_shop_bot.core.control import Control
    from secret_shop_bot.core.hotkey import HotkeyError, HotkeyListener
    from secret_shop_bot.core.input import create_input
    from secret_shop_bot.flows import ShopBot
    from secret_shop_bot.runner import Runner, format_summary
    from secret_shop_bot.vision.base import create_detector

    if detector is None:
        try:
            detector = create_detector(cfg)
        except NotImplementedError as e:
            raise SessionError(f"{e}. Use --mode template") from None

    control = control or Control()
    hotkeys = HotkeyListener({cfg.stop.panic_key: control.request_stop, cfg.stop.pause_key: control.toggle_pause})
    try:
        hotkeys.start()
    except HotkeyError as e:
        if not cfg.dry_run:
            raise SessionError(f"teclas de pânico/pausa indisponíveis ({e}); o modo real não roda sem elas") from None
        log.warning("teclas indisponíveis (%s); use o botão Parar ou Ctrl+C para parar", e)

    audit = None
    try:
        audit = Audit(cfg.audit.runs_dir, cfg.audit.shop_jpeg_quality)
        mode = "DRY-RUN (nada será gasto)" if cfg.dry_run else "REAL"
        log.info("sessão %s | registros em %s", mode, audit.dir)
        log.info("%s = parar | %s = pausar/retomar", cfg.stop.panic_key, cfg.stop.pause_key)
        cap = create_capturer(cfg.capture.backend, win)
        try:
            bot = ShopBot(cfg, cap, create_input(cfg.input.backend, win), detector, audit, control=control)
            runner = Runner(cfg, bot, control, read_balance=reader.read if reader else None, on_status=on_status)
            summary = runner.run(dialog_test=dialog_test)
        finally:
            hotkeys.stop()
            cap.close()

        summary.session_dir = str(audit.dir)
        lines = format_summary(summary, cfg)
        log.info("=== resumo da sessão ===")
        for line in lines:
            log.info("%s", line)
        (audit.dir / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        if record_dry_run(cfg, summary):
            log.info("dry-run concluído sem erro: esta configuração está validada para o modo real")
        log.info("registros: %s", audit.dir)
        return summary
    finally:
        hotkeys.stop()  # no-op if already stopped above
        if audit is not None:
            audit.close()
