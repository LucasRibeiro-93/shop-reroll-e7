"""Frame helpers. Frames are numpy uint8 arrays shaped (H, W, 3) in BGR order (OpenCV convention)."""
from __future__ import annotations

from pathlib import Path

import numpy as np


def is_black(frame: np.ndarray, threshold: float = 8.0) -> bool:
    """True for a blank capture: very dark, or practically a single flat color."""
    return float(frame.mean()) < threshold or float(frame.std()) < 2.0


def frame_diff(a: np.ndarray, b: np.ndarray) -> float:
    """Mean absolute per-pixel difference (0–255). Different shapes count as fully different."""
    if a.shape != b.shape:
        return float("inf")
    return float(np.abs(a.astype(np.int16) - b.astype(np.int16)).mean())


def crop_norm(frame: np.ndarray, x0: float, y0: float, x1: float, y1: float) -> np.ndarray:
    h, w = frame.shape[:2]
    return frame[int(y0 * h):max(int(y1 * h), int(y0 * h) + 1), int(x0 * w):max(int(x1 * w), int(x0 * w) + 1)]


def save_frame(frame: np.ndarray, path: str | Path, jpeg_quality: int = 90) -> Path:
    from PIL import Image

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.fromarray(np.ascontiguousarray(frame[:, :, ::-1]))  # BGR -> RGB
    if path.suffix.lower() in (".jpg", ".jpeg"):
        img.save(path, quality=jpeg_quality)
    else:
        img.save(path)
    return path


def load_frame(path: str | Path) -> np.ndarray:
    from PIL import Image

    with Image.open(path) as img:
        return np.asarray(img.convert("RGB"))[:, :, ::-1].copy()
