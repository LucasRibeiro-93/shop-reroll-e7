"""Entry point: startup checks, then the refresh loop (dry-run or real)."""
from __future__ import annotations

import argparse
import logging
import sys
import time

from secret_shop_bot.config import ConfigError, load_config

log = logging.getLogger("secret_shop_bot")


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog="secret-shop-bot", description="Automação do Secret Shop (Epic Seven, PC)")
    p.add_argument("--config", default="config.yaml", help="caminho do config.yaml")
    p.add_argument("--dry-run", action="store_true", help="detecta e loga, mas não confirma compras/refresh")
    p.add_argument("--snapshot", action="store_true", help="salva uma captura da área cliente e sai")
    p.add_argument("--check", action="store_true",
                   help="captura uma vez, roda a detecção, mostra o resultado e salva a imagem anotada (não clica)")
    p.add_argument("--mode", choices=["template", "ocr", "hybrid"], help="sobrescreve detection.mode do config")
    p.add_argument("--dialog-test", action="store_true",
                   help="dry-run: se nenhum alvo estiver disponível, abre o diálogo de compra de um item comum e cancela")
    p.add_argument("--gold", type=int,
                   help="saldo de gold agora; normalmente desnecessário: o bot lê o saldo no topo da tela")
    p.add_argument("--skystones", type=int,
                   help="saldo de skystones agora; normalmente desnecessário: o bot lê o saldo no topo da tela")
    p.add_argument("--max-refreshes", type=int, help="quantos refreshes fazer; sem ele, o bot pergunta ao iniciar")
    p.add_argument("--yes", action="store_true",
                   help="não pergunta nada (exige --max-refreshes ou stop.max_refreshes no config)")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")
    for handler in logging.getLogger().handlers:  # console; bot.log and error reports also get DEBUG
        handler.setLevel(logging.DEBUG if args.verbose else logging.INFO)
    try:
        cfg = load_config(args.config)
    except ConfigError as e:
        log.error("config inválido: %s", e)
        return 2
    if args.dry_run:
        cfg.dry_run = True
    if args.mode:
        cfg.detection.mode = args.mode
    if args.max_refreshes is not None:
        cfg.stop.max_refreshes = args.max_refreshes

    # Fail fast on missing optional dependencies before touching the game (a snapshot needs no detector).
    if not args.snapshot:
        from secret_shop_bot.vision.base import DependencyError, check_dependencies
        try:
            check_dependencies(cfg.detection)
        except DependencyError as e:
            log.error("%s", e)
            return 2

    from secret_shop_bot.core import win32
    from secret_shop_bot.core.capture import CaptureError, create_capturer
    from secret_shop_bot.core.imageutil import is_black, save_frame
    from secret_shop_bot.core.window import WindowError, ensure_client_size, find_window

    reader = None if args.snapshot else make_balance_reader()
    balance = None
    log.info("DPI awareness: %s", win32.enable_dpi_awareness())
    try:
        win = find_window(cfg.window.title, cfg.window.title_match)
        ensure_client_size(win, tuple(cfg.window.client_size), cfg.window.auto_resize)
        with create_capturer(cfg.capture.backend, win) as cap:
            frame = cap.grab()
            for attempt in range(3 if reader else 0):  # the top bar can be mid-animation: try a few frames
                if attempt:
                    time.sleep(0.4)
                    frame = cap.grab()
                balance = reader.read(frame)
                if balance:
                    break
    except (WindowError, CaptureError) as e:
        log.error("%s", e)
        return 1

    log.info("janela 0x%X '%s', área cliente %d×%d, captura %s ok", win.hwnd, win.title,
             frame.shape[1], frame.shape[0], cfg.capture.backend)
    if is_black(frame, cfg.capture.black_threshold):
        log.error("a captura com '%s' veio preta/vazia; rode o spike (Fase 0) para escolher outro backend",
                  cfg.capture.backend)
        return 1
    if args.snapshot:
        path = save_frame(frame, f"{cfg.audit.runs_dir}/snapshot_{time.strftime('%Y-%m-%d_%H%M%S')}.png")
        log.info("captura salva em %s", path)
        return 0

    sources = apply_balance(cfg, balance, args.gold, args.skystones)
    if args.check:
        return check_once(cfg, frame)

    if not cfg.dry_run and (cfg.stop.initial_gold is None or cfg.stop.initial_skystones is None):
        log.error("modo real exige o saldo inicial e não consegui lê-lo no topo da tela: deixe o jogo na tela "
                  "do Secret Shop sem diálogo aberto e tente de novo (ou passe --gold e --skystones)")
        return 2
    warn_missing_floors(cfg)
    if args.max_refreshes is None:
        if args.yes:
            if cfg.stop.max_refreshes is None:
                log.error("com --yes informe --max-refreshes N (ou stop.max_refreshes no config.yaml)")
                return 2
        else:
            try:
                cfg.stop.max_refreshes = ask_max_refreshes(cfg.stop.max_refreshes)
            except (EOFError, KeyboardInterrupt):
                log.info("cancelado pelo usuário")
                return 0
    if not cfg.dry_run and not args.yes and not confirm_real(cfg, sources):
        log.info("cancelado pelo usuário")
        return 0
    return run_session(cfg, win, args.dialog_test, reader)


def missing_floors(stop) -> list[str]:
    return [name for name, v in (("skystones", stop.min_skystones), ("gold", stop.min_gold)) if v is None]


def warn_missing_floors(cfg) -> None:
    """Missing floors don't block the run, but the user must know the bot may spend everything."""
    for name in missing_floors(cfg.stop):
        log.warning("ATENÇÃO: stop.min_%s não está preenchido no config.yaml: não há piso de %s, o bot pode "
                    "gastar até acabar (só para pelo número de refreshes)", name, name)


def ask_max_refreshes(default: int | None, ask=input) -> int:
    """Ask how many refreshes this session should do. Enter accepts the config value, if there is one."""
    hint = f" [Enter = {default}]" if default is not None else ""
    while True:
        answer = ask(f"Quantos refreshes fazer nesta sessão?{hint}: ").strip()
        if not answer and default is not None:
            return default
        if answer.isdigit() and int(answer) > 0:
            return int(answer)
        print("  digite um número inteiro maior que zero")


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


def confirm_real(cfg, sources: dict[str, str] | None = None) -> bool:
    s = cfg.stop
    src = sources or {}
    print("\n=== MODO REAL: o bot vai GASTAR skystones e gold ===")
    print(f"  saldo inicial: gold {s.initial_gold:,} ({src.get('gold', 'config.yaml')}) | "
          f"skystones {s.initial_skystones:,} ({src.get('skystones', 'config.yaml')})")
    floors = [f"{name} < {v:,}" for name, v in (("skystones", s.min_skystones), ("gold", s.min_gold)) if v is not None]
    print(f"  para em: {', '.join([f'{s.max_refreshes} refreshes'] + floors)}")
    for name in missing_floors(s):
        print(f"  ATENÇÃO: sem piso de {name} (stop.min_{name} vazio no config.yaml)")
    print(f"  compra: {', '.join(f'{t.name} ({t.expected_price:,})' for t in cfg.targets)}")
    print(f"  teclas: {s.panic_key} = parar, {s.pause_key} = pausar/retomar")
    return input("Digite SIM para começar: ").strip().upper() == "SIM"


def run_session(cfg, win, dialog_test: bool = False, reader=None) -> int:
    """The refresh loop. In dry-run nothing is spent: dialogs open and are cancelled."""
    from secret_shop_bot.core.audit import Audit
    from secret_shop_bot.core.capture import create_capturer
    from secret_shop_bot.core.control import Control
    from secret_shop_bot.core.hotkey import HotkeyError, HotkeyListener
    from secret_shop_bot.core.input import create_input
    from secret_shop_bot.flows import ShopBot
    from secret_shop_bot.runner import Runner, format_summary
    from secret_shop_bot.vision.base import create_detector

    try:
        det = create_detector(cfg)
    except NotImplementedError as e:
        log.error("%s. Use --mode template", e)
        return 2

    control = Control()
    hotkeys = HotkeyListener({cfg.stop.panic_key: control.request_stop, cfg.stop.pause_key: control.toggle_pause})
    try:
        hotkeys.start()
    except HotkeyError as e:
        if not cfg.dry_run:
            log.error("teclas de pânico/pausa indisponíveis (%s); o modo real não roda sem elas", e)
            return 2
        log.warning("teclas indisponíveis (%s); use Ctrl+C para parar", e)

    audit = Audit(cfg.audit.runs_dir, cfg.audit.shop_jpeg_quality)
    mode = "DRY-RUN (nada será gasto)" if cfg.dry_run else "REAL"
    log.info("sessão %s | registros em %s", mode, audit.dir)
    log.info("%s = parar | %s = pausar/retomar | Ctrl+C nesta janela também para",
             cfg.stop.panic_key, cfg.stop.pause_key)
    cap = create_capturer(cfg.capture.backend, win)
    bot = ShopBot(cfg, cap, create_input(cfg.input.backend, win), det, audit, control=control)
    try:
        summary = Runner(cfg, bot, control, read_balance=reader.read if reader else None).run(dialog_test=dialog_test)
    finally:
        hotkeys.stop()
        cap.close()

    lines = format_summary(summary, cfg)
    log.info("=== resumo da sessão ===")
    for line in lines:
        log.info("%s", line)
    (audit.dir / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    log.info("registros: %s", audit.dir)
    audit.close()
    return 0 if summary.clean_stop else 1


def check_once(cfg, frame) -> int:
    """Run the detector on one frame, print what it sees and save an annotated copy. Never clicks."""
    from PIL import Image, ImageDraw

    from secret_shop_bot.vision.base import create_detector

    try:
        det = create_detector(cfg)
    except NotImplementedError as e:
        log.error("%s. Use --mode template", e)
        return 2
    kind = det.screen_kind(frame)
    log.info("tela: %s", kind)
    img = Image.fromarray(frame[:, :, ::-1].copy())
    draw = ImageDraw.Draw(img)
    if kind == "shop":
        log.info("notificação de compra visível: %s", det.notification_visible(frame))
        targets = det.find_targets(frame)
        if not targets:
            log.info("nenhum alvo visível nesta parte da lista")
        for d in targets:
            state = "DISPONÍVEL (1/1)" if d.available else "comprado (0/1)"
            log.info("alvo: %-20s %s  confiança=%.3f  botão Buy=%s", d.name, state, d.confidence_template, d.buy_box)
            x, y, w, h = d.box
            color = (0, 255, 0) if d.available else (160, 160, 160)
            draw.rectangle((x, y, x + w, y + h), outline=color, width=3)
            bx, by, bw, bh = d.buy_box
            draw.rectangle((bx, by, bx + bw, by + bh), outline=(255, 255, 0), width=2)
            draw.text((x + 4, y + 4), f"{d.name} {d.confidence_template:.2f}", fill=color)
    elif kind == "buy_dialog":
        item, score = det.dialog_item(frame)
        log.info("item no diálogo de compra: %s (%.3f)", item or "não reconhecido", score)
    path = f"{cfg.audit.runs_dir}/check_{time.strftime('%Y-%m-%d_%H%M%S')}.png"
    from pathlib import Path
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    log.info("imagem anotada: %s", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
