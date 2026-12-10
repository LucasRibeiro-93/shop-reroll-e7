"""Stop / pause requests shared between the hotkey thread and the bot."""
from __future__ import annotations

import logging
import threading

log = logging.getLogger(__name__)


class StopRequested(Exception):
    """Raised at the next safe point after a stop was requested (panic key, Ctrl+C)."""


class Control:
    def __init__(self):
        self._stop = threading.Event()
        self._paused = threading.Event()
        self.stop_reason = ""

    def request_stop(self, reason: str = "tecla de pânico") -> None:
        if not self._stop.is_set():
            self.stop_reason = reason
            log.warning("PARADA solicitada (%s): o bot para no próximo ponto seguro", reason)
        self._stop.set()
        self._paused.clear()

    def toggle_pause(self) -> None:
        if self._paused.is_set():
            self._paused.clear()
            log.warning("RETOMADO")
        else:
            self._paused.set()
            log.warning("PAUSADO: aperte a tecla de pausa de novo para retomar")

    @property
    def stopping(self) -> bool:
        return self._stop.is_set()

    @property
    def paused(self) -> bool:
        return self._paused.is_set()
