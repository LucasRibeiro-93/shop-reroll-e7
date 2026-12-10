import importlib.util

import pytest

from secret_shop_bot.config import build_config
from secret_shop_bot.vision import base
from secret_shop_bot.vision.base import DependencyError, check_dependencies, create_detector


def _fake_missing(monkeypatch, *missing):
    real = importlib.util.find_spec
    monkeypatch.setattr(base.importlib.util, "find_spec",
                        lambda name, *a: None if name in missing else real(name, *a))


@pytest.mark.parametrize("mode, missing, hint", [
    ("template", ["cv2"], r"pip install \.\[template\]"),
    ("ocr", ["rapidocr_onnxruntime"], r"pip install \.\[ocr\]"),
    ("hybrid", ["cv2"], "opencv-python"),
    ("hybrid", ["rapidocr_onnxruntime"], "rapidocr"),
])
def test_missing_dependency_has_install_hint(monkeypatch, mode, missing, hint):
    _fake_missing(monkeypatch, *missing)
    with pytest.raises(DependencyError, match=hint):
        check_dependencies(build_config({"detection": {"mode": mode}}).detection)


def test_template_mode_does_not_require_ocr(monkeypatch):
    _fake_missing(monkeypatch, "rapidocr_onnxruntime", "pytesseract")
    monkeypatch.setattr(base.importlib.util, "find_spec",
                        lambda name, *a: object() if name == "cv2" else None)
    check_dependencies(build_config({"detection": {"mode": "template"}}).detection)


def test_tesseract_needs_binary(monkeypatch):
    monkeypatch.setattr(base.importlib.util, "find_spec", lambda name, *a: object())
    monkeypatch.setattr(base.shutil, "which", lambda name: None)
    det = build_config({"detection": {"mode": "ocr", "ocr_engine": "tesseract"}}).detection
    with pytest.raises(DependencyError, match="binário do Tesseract"):
        check_dependencies(det)


def test_unimplemented_detector_reports_phase(monkeypatch):
    monkeypatch.setattr(base.importlib.util, "find_spec", lambda name, *a: object())
    with pytest.raises(NotImplementedError, match="Fase 3"):
        create_detector(build_config({"detection": {"mode": "ocr"}}))
