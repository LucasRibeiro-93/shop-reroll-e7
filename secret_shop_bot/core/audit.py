"""Session records: runs/<timestamp>/events.csv + screenshots. (Minimal for Phase 4; Phase 6 expands it.)"""
from __future__ import annotations

import csv
import logging
import time
from pathlib import Path

import numpy as np

from secret_shop_bot.core.imageutil import save_frame

log = logging.getLogger(__name__)

FIELDS = ["timestamp", "iteration", "refresh_no", "event", "item", "confidence_template", "detail", "screenshot"]


class Audit:
    def __init__(self, runs_dir: str | Path, jpeg_quality: int = 70, session: str | None = None):
        self.dir = Path(runs_dir) / (session or time.strftime("%Y-%m-%d_%H%M%S"))
        self.dir.mkdir(parents=True, exist_ok=True)
        self.jpeg_quality = jpeg_quality
        self.iteration = 0
        self.refresh_no = 0
        self._csv_path = self.dir / "events.csv"
        with self._csv_path.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(FIELDS)
        self._add_file_log()

    def _add_file_log(self) -> None:
        from secret_shop_bot.core.debug_report import RingLog

        logger = logging.getLogger("secret_shop_bot")
        logger.setLevel(logging.DEBUG)  # bot.log and the error report keep the details; console stays INFO
        handler = logging.FileHandler(self.dir / "bot.log", encoding="utf-8")
        handler.setLevel(logging.DEBUG)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
        self._ring = RingLog()
        logger.addHandler(handler)
        logger.addHandler(self._ring)
        self._handler = handler

    def recent_log(self) -> list[str]:
        return list(self._ring.lines)

    def close(self) -> None:
        logger = logging.getLogger("secret_shop_bot")
        logger.removeHandler(self._handler)
        logger.removeHandler(self._ring)
        self._handler.close()

    def screenshot(self, frame: np.ndarray, folder: str, label: str, jpeg: bool = False) -> Path:
        stamp = time.strftime("%Y-%m-%d_%H-%M-%S") + f"_{int(time.time() * 1000) % 1000:03d}"
        ext = "jpg" if jpeg else "png"
        return save_frame(frame, self.dir / folder / f"{stamp}_{label}.{ext}", self.jpeg_quality)

    def event(self, event: str, item: str = "", confidence: float | None = None, detail: str = "",
              screenshot: Path | None = None) -> None:
        row = [time.strftime("%Y-%m-%d %H:%M:%S"), self.iteration, self.refresh_no, event, item,
               "" if confidence is None else f"{confidence:.3f}", detail,
               "" if screenshot is None else str(screenshot.relative_to(self.dir))]
        with self._csv_path.open("a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(row)
        log.info("evento %-18s %s %s", event, item, detail)
