"""Command line: startup checks, then the refresh loop (dry-run or real).

The work itself lives in session.py, shared with the interface; this module only parses arguments,
asks the questions in the terminal and logs the results.
"""
from __future__ import annotations

import argparse
import logging
import sys
import time

from secret_shop_bot.config import ConfigError, load_config
from secret_shop_bot.session import (FAIL, WARN, SessionError, check_frame, last_dry_run, log_check,
                                     missing_floors, open_game, preflight, run_session)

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

    from secret_shop_bot.core import win32
    log.info("DPI awareness: %s", win32.enable_dpi_awareness())

    if args.snapshot:
        return snapshot(cfg)

    pf = preflight(cfg, args.gold, args.skystones)
    skip = {"dry_run"} if (cfg.dry_run or args.check) else set()
    log_preflight(pf, skip)
    if pf.blocked:
        return 2 if pf.blocked.key == "deps" else 1
    if args.check:
        return check_once(cfg, pf.frame, pf.detector)

    if not cfg.dry_run and (cfg.stop.initial_gold is None or cfg.stop.initial_skystones is None):
        log.error("modo real exige o saldo inicial e não consegui lê-lo no topo da tela: deixe o jogo na tela "
                  "do Secret Shop sem diálogo aberto e tente de novo (ou passe --gold e --skystones)")
        return 2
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
    if not cfg.dry_run and not args.yes and not confirm_real(cfg, pf.balance_sources):
        log.info("cancelado pelo usuário")
        return 0
    try:
        summary = run_session(cfg, pf.win, reader=pf.reader, detector=pf.detector, dialog_test=args.dialog_test)
    except SessionError as e:
        log.error("%s", e)
        return 2
    return 0 if summary.clean_stop else 1


def snapshot(cfg) -> int:
    from secret_shop_bot.core.capture import CaptureError
    from secret_shop_bot.core.imageutil import save_frame
    from secret_shop_bot.core.window import WindowError

    try:
        win, frame = open_game(cfg)
    except (WindowError, CaptureError) as e:
        log.error("%s", e)
        return 1
    log.info("janela 0x%X '%s', área cliente %d×%d, captura %s ok", win.hwnd, win.title,
             frame.shape[1], frame.shape[0], cfg.capture.backend)
    path = save_frame(frame, f"{cfg.audit.runs_dir}/snapshot_{time.strftime('%Y-%m-%d_%H%M%S')}.png")
    log.info("captura salva em %s", path)
    return 0


def log_preflight(pf, skip: set[str] = frozenset()) -> None:
    for c in pf.checks:
        if c.key in skip:
            continue
        text = f"{c.label}: {c.message}" if c.message else c.label
        if c.status == FAIL:
            log.error("[falha] %s%s", text, f" -> {c.hint}" if c.hint else "")
        elif c.status == WARN:
            log.warning("[aviso] %s%s", text, f" -> {c.hint}" if c.hint else "")
        else:
            log.info("[ok] %s", text)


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
    if not last_dry_run(cfg):
        print("  ATENÇÃO: você ainda não rodou o teste sem gastar (run_dryrun.bat) com esta configuração")
    print(f"  compra: {', '.join(f'{t.name} ({t.expected_price:,})' for t in cfg.targets)}")
    print(f"  teclas: {s.panic_key} = parar, {s.pause_key} = pausar/retomar")
    return input("Digite SIM para começar: ").strip().upper() == "SIM"


def check_once(cfg, frame, detector) -> int:
    """Run the detector on one frame, log what it sees and save an annotated copy. Never clicks."""
    from secret_shop_bot.core.imageutil import save_frame

    res = check_frame(detector, frame)
    log_check(res)
    path = save_frame(res.annotated, f"{cfg.audit.runs_dir}/check_{time.strftime('%Y-%m-%d_%H%M%S')}.png")
    log.info("imagem anotada: %s", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
