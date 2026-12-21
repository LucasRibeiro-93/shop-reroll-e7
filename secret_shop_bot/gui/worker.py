"""Runs the bot off the interface thread. Everything comes back through one queue as (kind, ...) tuples:

    ("log", levelno, line)         a log line from the "secret_shop_bot" logger
    ("status", Status)             progress, once per iteration
    ("done", task, result)         a task finished; result is the function's return value
    ("failed", task, message)      a task raised

Tk must only be touched from its own thread, so the interface drains this queue with after().
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("secret_shop_bot")

LOG_FORMAT = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")


class QueueLogHandler(logging.Handler):
    def __init__(self, events: queue.Queue):
        super().__init__(level=logging.DEBUG)
        self.events = events
        self.setFormatter(LOG_FORMAT)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.events.put(("log", record.levelno, self.format(record)))
        except Exception:
            self.handleError(record)


def attach_log(events: queue.Queue) -> QueueLogHandler:
    logger = logging.getLogger("secret_shop_bot")
    logger.setLevel(logging.DEBUG)  # the view filters; "Detalhado" shows DEBUG too
    handler = QueueLogHandler(events)
    logger.addHandler(handler)
    return handler


class Worker:
    """One task at a time on a background thread."""

    def __init__(self, events: queue.Queue):
        self.events = events
        self._thread: threading.Thread | None = None
        self.task = ""

    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, task: str, fn: Callable[..., Any], *args, **kwargs) -> bool:
        if self.busy:
            return False
        self.task = task

        def target():
            try:
                result = fn(*args, **kwargs)
            except BaseException as e:  # noqa: BLE001 - report everything to the interface
                log.exception("erro em %s", task)
                self.events.put(("failed", task, f"{type(e).__name__}: {e}"))
            else:
                self.events.put(("done", task, result))

        self._thread = threading.Thread(target=target, name=f"bot-{task}", daemon=True)
        self._thread.start()
        return True

    def join(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)


# --- tasks ------------------------------------------------------------------------------
@dataclass
class Verified:
    preflight: Any            # session.Preflight
    check: Any = None         # session.CheckResult, when the screen could be analysed
    image: Path | None = None # annotated image saved under runs/


def verify(cfg, gold: int | None = None, skystones: int | None = None) -> Verified:
    """Preflight plus a look at what the bot sees. Never clicks."""
    from secret_shop_bot.core.imageutil import save_frame
    from secret_shop_bot.session import check_frame, log_check, preflight

    log.info("verificando o sistema (nada é clicado)")
    pf = preflight(cfg, gold, skystones)
    out = Verified(pf)
    if pf.frame is not None and pf.detector is not None and not pf.blocked:
        out.check = check_frame(pf.detector, pf.frame)
        log_check(out.check)
        out.image = save_frame(out.check.annotated,
                               Path(cfg.audit.runs_dir) / f"check_{time.strftime('%Y-%m-%d_%H%M%S')}.png")
    for c in pf.checks:
        level = {"fail": logging.ERROR, "warn": logging.WARNING}.get(c.status, logging.INFO)
        log.log(level, "[%s] %s%s", {"fail": "falha", "warn": "aviso"}.get(c.status, "ok"), c.label,
                f": {c.message}" if c.message else "")
    return out


def run(cfg, pf, control, events: queue.Queue):
    """The refresh loop with a preflight already done on this same cfg. Returns the Summary."""
    from secret_shop_bot.session import run_session

    return run_session(cfg, pf.win, control=control, reader=pf.reader, detector=pf.detector,
                       on_status=lambda st: events.put(("status", st)))
