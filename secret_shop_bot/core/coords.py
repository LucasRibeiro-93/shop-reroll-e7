"""Normalized (0–1, relative to the client area) <-> pixel conversions. Pure functions."""
from __future__ import annotations


def norm_to_px(nx: float, ny: float, width: int, height: int) -> tuple[int, int]:
    """Map a normalized point to a client pixel, clamped inside the client area."""
    x = int(round(nx * (width - 1)))
    y = int(round(ny * (height - 1)))
    return min(max(x, 0), width - 1), min(max(y, 0), height - 1)


def px_to_norm(x: int, y: int, width: int, height: int) -> tuple[float, float]:
    return x / (width - 1), y / (height - 1)


def norm_rect_to_px(rect: tuple[float, float, float, float], width: int, height: int) -> tuple[int, int, int, int]:
    """(x0, y0, x1, y1) normalized -> (left, top, w, h) in pixels."""
    x0, y0 = norm_to_px(rect[0], rect[1], width, height)
    x1, y1 = norm_to_px(rect[2], rect[3], width, height)
    return x0, y0, max(x1 - x0, 1), max(y1 - y0, 1)


def parse_point(text: str) -> tuple[float, float]:
    """Parse 'NX,NY' (normalized, e.g. '0.95,0.05')."""
    try:
        nx, ny = (float(v) for v in text.split(","))
    except ValueError:
        raise ValueError(f"ponto inválido {text!r}; use NX,NY normalizado, ex.: 0.95,0.05") from None
    if not (0 <= nx <= 1 and 0 <= ny <= 1):
        raise ValueError(f"ponto {text!r} fora de 0–1")
    return nx, ny
