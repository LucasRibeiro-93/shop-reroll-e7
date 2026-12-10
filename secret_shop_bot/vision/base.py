"""Detector interface and factory.

cv2 and the OCR engines are imported only inside the factory, and only for the selected mode,
so each mode requires installing just its own extras.
"""
from __future__ import annotations

import importlib
import importlib.util
import shutil
from abc import ABC, abstractmethod
from dataclasses import dataclass
from types import SimpleNamespace

import numpy as np


class DependencyError(RuntimeError):
    pass


@dataclass
class Detection:
    name: str                          # target name, e.g. "Covenant Bookmarks"
    box: tuple[int, int, int, int]     # row (left, top, width, height) in client pixels
    buy_box: tuple[int, int, int, int] | None = None
    available: bool | None = None      # True = 1/1, False = 0/1 (bought), None = unknown
    confidence_template: float | None = None
    confidence_ocr: float | None = None


class Detector(ABC):
    @abstractmethod
    def find_targets(self, frame: np.ndarray) -> list[Detection]:
        """Target rows fully visible in the list ROI of this frame."""

    @abstractmethod
    def screen_kind(self, frame: np.ndarray) -> str:
        """One of: 'shop', 'buy_dialog', 'refresh_dialog', 'unknown'."""

    def find_rows(self, frame: np.ndarray) -> list[Detection]:
        """Every fully visible shop row, any item (name ''). Used by the dry-run dialog test."""
        raise NotImplementedError

    @abstractmethod
    def notification_visible(self, frame: np.ndarray) -> bool:
        """True while the post-purchase 'item obtained' notification is on screen. Its animation
        covers rows near the top, so scans are only trusted once it's gone."""

    @abstractmethod
    def dialog_item(self, frame: np.ndarray) -> tuple[str | None, float]:
        """Target shown in the buy dialog and its confidence; (None, score) when not sure.
        Only meaningful when screen_kind(frame) == 'buy_dialog'."""


def _missing_modules(mode: str, det: SimpleNamespace) -> list[str]:
    missing = []
    if mode in ("template", "hybrid") and importlib.util.find_spec("cv2") is None:
        missing.append(f"modo {mode} requer opencv-python: pip install .[template]")
    if mode in ("ocr", "hybrid"):
        if det.ocr_engine == "rapidocr":
            if importlib.util.find_spec("rapidocr_onnxruntime") is None:
                missing.append(f"modo {mode} com ocr_engine rapidocr requer rapidocr-onnxruntime: pip install .[ocr]")
        else:
            if importlib.util.find_spec("pytesseract") is None:
                missing.append(f"modo {mode} com ocr_engine tesseract requer pytesseract: pip install .[tesseract]")
            if not (det.tesseract_cmd or shutil.which("tesseract")):
                missing.append("ocr_engine tesseract requer o binário do Tesseract no PATH "
                               "(ou detection.tesseract_cmd apontando para tesseract.exe)")
    return missing


def check_dependencies(det: SimpleNamespace) -> None:
    """Fail fast at startup with an install hint if the configured mode lacks a package."""
    missing = _missing_modules(det.mode, det)
    if missing:
        raise DependencyError("\n".join(missing))


_IMPLEMENTATIONS = {
    "template": ("secret_shop_bot.vision.template", "TemplateDetector"),
    "ocr": ("secret_shop_bot.vision.ocr", "OcrDetector"),
    "hybrid": ("secret_shop_bot.vision.hybrid", "HybridDetector"),
}


def create_detector(cfg: SimpleNamespace) -> Detector:
    check_dependencies(cfg.detection)
    module_name, cls_name = _IMPLEMENTATIONS[cfg.detection.mode]
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as e:
        if e.name == module_name:
            raise NotImplementedError(f"detector '{cfg.detection.mode}' ainda não implementado (Fase 3)") from None
        raise
    return getattr(module, cls_name)(cfg)
