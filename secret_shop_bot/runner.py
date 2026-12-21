"""Phase 5: the main loop (plan section 5) with stop conditions, pacing and an internal balance ledger.

The balance starts from stop.initial_gold / stop.initial_skystones (main.py fills them from the game's
top bar, see vision/balance.py) and is updated by the bot's own actions: refresh cost per refresh, the
target's expected price per confirmed purchase. In dry-run the same bookkeeping is simulated, so the stop
conditions can be exercised without spending anything.

In real mode the top bar is read again after every scan and the ledger follows it, but only downwards: a
reading above the ledger is logged and ignored, so a misread can never push the bot past a floor.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import TYPE_CHECKING, Callable

import numpy as np

from secret_shop_bot.core.control import Control, StopRequested
from secret_shop_bot.flows import BuyResult, ShopBot, UnexpectedScreen
from secret_shop_bot.vision.base import Detection

if TYPE_CHECKING:
    from secret_shop_bot.vision.balance import Balance  # needs cv2; only for the type hint

log = logging.getLogger(__name__)


class StopCondition(Exception):
    pass


class PurchaseNotConfirmed(StopCondition):
    """A stop that needs investigating: the debug report is written for it."""


@dataclass
class Ledger:
    gold: int | None
    skystones: int | None
    refreshes: int = 0
    gold_spent: int = 0
    skystones_spent: int = 0
    bought: dict[str, int] = field(default_factory=dict)
    dialogs_cancelled: int = 0   # dry-run: purchases that would have happened


@dataclass
class Summary:
    reason: str
    ledger: Ledger
    iterations: int
    elapsed_s: float
    dry_run: bool
    clean_stop: bool             # True for limits/panic; False for unexpected screens and errors
    debug_report: str | None = None  # folder with everything needed to diagnose an error stop
    session_dir: str | None = None   # runs/<session>, filled in by session.run_session


@dataclass
class Status:
    """Progress snapshot sent to on_status once per iteration (for the interface)."""
    iteration: int
    refreshes: int
    max_refreshes: int | None
    gold: int | None
    skystones: int | None
    gold_spent: int
    skystones_spent: int
    bought: dict[str, int]
    dialogs_cancelled: int
    elapsed_s: float
    dry_run: bool
    session_dir: str = ""        # runs/<session>: where this session's records go


class Runner:
    def __init__(self, cfg: SimpleNamespace, bot: ShopBot, control: Control,
                 clock: Callable[[], float] = time.monotonic, beep: Callable[[], None] | None = None,
                 read_balance: Callable[[np.ndarray], Balance | None] | None = None,
                 on_status: Callable[[Status], None] | None = None):
        self.cfg = cfg
        self.on_status = on_status
        self.read_balance = read_balance
        self.bot = bot
        self.control = control
        self.clock = clock
        self.beep = beep or _beep
        self.targets = {t.name: t for t in cfg.targets}
        self.ledger = Ledger(gold=cfg.stop.initial_gold, skystones=cfg.stop.initial_skystones)
        self.iterations = 0

    # --- limits -----------------------------------------------------------------------
    def check_before_buy(self, target: Detection) -> None:
        price = getattr(self.targets[target.name], "expected_price", None) or 0
        g, floor = self.ledger.gold, self.cfg.stop.min_gold
        if g is not None and floor is not None and g - price < floor:
            raise StopCondition(f"piso de gold: comprar {target.name} ({price:,}) deixaria {g - price:,} "
                                f"< {self.cfg.stop.min_gold:,}")

    def refresh_blocker(self) -> str | None:
        s = self.cfg.stop
        if s.max_refreshes is not None and self.ledger.refreshes >= s.max_refreshes:
            return f"limite de refreshes atingido ({self.ledger.refreshes}/{s.max_refreshes})"
        if (s.min_skystones is not None and self.ledger.skystones is not None
                and self.ledger.skystones - s.refresh_cost < s.min_skystones):
            return (f"piso de skystones: refresh deixaria {self.ledger.skystones - s.refresh_cost:,} "
                    f"< {s.min_skystones:,}")
        if s.min_gold is not None and self.ledger.gold is not None and self.ledger.gold < s.min_gold:
            return f"piso de gold: {self.ledger.gold:,} < {s.min_gold:,}"
        return None

    # --- bookkeeping --------------------------------------------------------------------
    def account_purchase(self, p: BuyResult) -> None:
        if p.outcome == "bought":
            price = getattr(self.targets[p.item], "expected_price", None) or 0
            self.ledger.bought[p.item] = self.ledger.bought.get(p.item, 0) + 1
            self.ledger.gold_spent += price
            if self.ledger.gold is not None:
                self.ledger.gold -= price
        elif p.outcome == "dry_run":
            self.ledger.dialogs_cancelled += 1
        elif p.outcome == "not_confirmed":
            raise PurchaseNotConfirmed(f"compra de {p.item} não confirmada (linha não ficou 0/1): confira o jogo")
        elif p.outcome == "mismatch":
            log.warning("ALERTA: diálogo de compra mostrava outro item (%s); cancelado", p.detail)

    def account_refresh(self) -> None:
        cost = self.cfg.stop.refresh_cost
        self.ledger.refreshes += 1
        self.ledger.skystones_spent += cost
        if self.ledger.skystones is not None:
            self.ledger.skystones -= cost

    def sync_balance(self, frame: np.ndarray | None) -> None:
        """Bring the ledger in line with the balance shown in the game's top bar (see module docstring)."""
        if self.read_balance is None or frame is None:
            return
        try:
            seen = self.read_balance(frame)
        except Exception:
            log.debug("falha ao ler o saldo na tela", exc_info=True)
            return
        if seen is None:
            return
        for name, value in (("gold", seen.gold), ("skystones", seen.skystones)):
            have = getattr(self.ledger, name)
            if have is None:
                setattr(self.ledger, name, value)
                log.info("saldo de %s lido na tela: %s", name, f"{value:,}")
            elif self.cfg.dry_run or value == have:
                continue  # dry-run: nothing is really spent, the ledger simulates it
            elif value < have:
                log.info("%s ajustado pela tela: %s -> %s (diferença %s)", name, f"{have:,}", f"{value:,}",
                         f"{value - have:,}")
                self.bot.audit.event("balance_sync", item=name, detail=f"{have} -> {value}")
                setattr(self.ledger, name, value)
            else:
                log.warning("%s na tela (%s) maior que o contabilizado (%s); mantendo o contabilizado",
                            name, f"{value:,}", f"{have:,}")

    def status(self, started: float) -> str:
        L = self.ledger
        items = ", ".join(f"{n} {c}" for n, c in L.bought.items()) or "nenhum"
        bal = (f"skystones {L.skystones:,}" if L.skystones is not None else "skystones ?") + " | " + \
              (f"gold {L.gold:,}" if L.gold is not None else "gold ?")
        return (f"iteração {self.iterations} | refresh {L.refreshes}/{self.cfg.stop.max_refreshes or '∞'} | {bal} | "
                f"comprados: {items} | {_hms(self.clock() - started)}")

    def snapshot(self, started: float) -> Status:
        L = self.ledger
        return Status(self.iterations, L.refreshes, self.cfg.stop.max_refreshes, L.gold, L.skystones,
                      L.gold_spent, L.skystones_spent, dict(L.bought), L.dialogs_cancelled,
                      self.clock() - started, self.cfg.dry_run, str(getattr(self.bot.audit, "dir", "")))

    def report_status(self, started: float) -> None:
        if self.on_status is None:
            return
        try:
            self.on_status(self.snapshot(started))
        except Exception:  # a display problem must never stop the bot
            log.debug("falha no on_status", exc_info=True)

    # --- loop -------------------------------------------------------------------------
    def run(self, dialog_test: bool = False) -> Summary:
        hz, bot = self.bot.hz, self.bot
        bot.before_buy = self.check_before_buy
        bot.on_purchase = self.account_purchase  # counted right away, even if the scan fails afterwards
        started = self.clock()
        next_break = hz.next_long_break_after()
        reason, clean, error = "", True, None
        try:
            while True:
                self.iterations += 1
                bot.audit.iteration = self.iterations
                it_start = self.clock()
                bot.wait(hz.iteration_delay_s())
                # The game puts the list back on top after a refresh. In dry-run the refresh is cancelled
                # and the list stays where the scan left it, so go back up every time.
                scan = bot.scan_shop(from_top=self.iterations == 1 or self.cfg.dry_run)
                if dialog_test and self.cfg.dry_run and self.iterations == 1 and not scan.purchases:
                    bot.dialog_test()
                self.sync_balance(scan.frame)
                log.info("%s", self.status(started))
                self.report_status(started)

                blocker = self.refresh_blocker()
                if blocker:
                    raise StopCondition(blocker)
                if hz.hesitate():
                    bot.hesitate()
                min_s = self.cfg.humanize.min_seconds_per_refresh
                if self.clock() - it_start < min_s:
                    bot.wait(min_s - (self.clock() - it_start))
                bot.refresh_flow()
                self.account_refresh()

                if self.ledger.refreshes >= next_break and self.refresh_blocker() is None:
                    pause_s = hz.long_break_s()
                    log.info("pausa longa de %s (a cada ~%d refreshes)", _hms(pause_s), next_break)
                    bot.audit.event("long_break", detail=f"{pause_s:.0f}s")
                    bot.wait(pause_s)
                    next_break = self.ledger.refreshes + hz.next_long_break_after()
        except PurchaseNotConfirmed as e:
            reason, clean, error = str(e), False, e
            self.beep()
        except StopCondition as e:
            reason = str(e)
        except StopRequested:
            reason = f"parada manual ({self.control.stop_reason})"
            bot.cleanup()
        except KeyboardInterrupt:
            reason = "parada manual (Ctrl+C)"
            bot.cleanup()
        except UnexpectedScreen as e:
            reason, clean, error = f"{e} (screenshot: {e.screenshot})", False, e
            self.beep()
        except Exception as e:  # anything else: stop, leave the game on a clean screen, keep the evidence
            log.exception("erro inesperado")
            reason, clean, error = f"erro inesperado: {type(e).__name__}: {e}", False, e
            self.beep()
        self.report_status(started)  # final numbers (the last refresh is counted after the last report)
        report = None
        if not clean:
            # Written before any cleanup click, so the frames show the screen exactly as the bot left it.
            report = bot.write_debug_report(reason, error, {"ledger": vars(self.ledger), "iterations": self.iterations})
            if not isinstance(error, (UnexpectedScreen, PurchaseNotConfirmed)):
                bot.cleanup()
        bot.audit.event("stop", detail=reason + (f" | relatório: {report}" if report else ""))
        return Summary(reason, self.ledger, self.iterations, self.clock() - started, self.cfg.dry_run, clean,
                       str(report) if report else None)


def format_summary(s: Summary, cfg: SimpleNamespace) -> list[str]:
    L = s.ledger
    qty = {t.name: getattr(t, "quantity", None) for t in cfg.targets}
    lines = [
        f"motivo da parada: {s.reason}",
        f"modo: {'DRY-RUN (nada foi gasto; valores simulados)' if s.dry_run else 'REAL'}",
        f"tempo: {_hms(s.elapsed_s)}  |  iterações: {s.iterations}  |  refreshes: {L.refreshes}",
        f"skystones gastos: {L.skystones_spent:,}" + (f"  (saldo estimado: {L.skystones:,})" if L.skystones is not None else ""),
        f"gold gasto: {L.gold_spent:,}" + (f"  (saldo estimado: {L.gold:,})" if L.gold is not None else ""),
    ]
    if s.dry_run:
        lines.append(f"compras simuladas (diálogo aberto e cancelado): {L.dialogs_cancelled}")
    for name, count in L.bought.items():
        units = f" = {count * qty[name]} unidades" if qty.get(name) else ""
        per = f", 1 a cada {L.refreshes / count:.1f} refreshes" if count and L.refreshes else ""
        lines.append(f"comprado: {name} ×{count}{units}{per}")
    if not L.bought and not s.dry_run:
        lines.append("nenhum alvo comprado")
    if s.debug_report:
        lines.append(f"RELATÓRIO DE ERRO (envie esta pasta para análise): {s.debug_report}")
    return lines


def _hms(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 3600:d}h{seconds % 3600 // 60:02d}m{seconds % 60:02d}s"


def _beep() -> None:
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONHAND)
    except Exception:
        pass
