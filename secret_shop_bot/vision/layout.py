"""Screen layout (assets/layout.yaml) scaled to the actual frame size."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parents[1]
ASSETS_DIR = PACKAGE_DIR / "assets"
TEMPLATES_DIR = ASSETS_DIR / "templates"
LAYOUT_PATH = ASSETS_DIR / "layout.yaml"

Box = tuple[int, int, int, int]  # x0, y0, x1, y1


@lru_cache(maxsize=4)
def load_layout_raw(path: str = str(LAYOUT_PATH)) -> dict:
    import yaml

    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


@dataclass(frozen=True)
class Layout:
    raw: dict
    width: int
    height: int

    @classmethod
    def for_frame(cls, width: int, height: int, path: str = str(LAYOUT_PATH)) -> "Layout":
        return cls(load_layout_raw(path), width, height)

    @property
    def sx(self) -> float:
        return self.width / self.raw["reference_size"][0]

    @property
    def sy(self) -> float:
        return self.height / self.raw["reference_size"][1]

    @property
    def is_reference_size(self) -> bool:
        return (self.width, self.height) == tuple(self.raw["reference_size"])

    def _scale(self, box) -> Box:
        x0, y0, x1, y1 = box
        return (round(x0 * self.sx), round(y0 * self.sy), round(x1 * self.sx), round(y1 * self.sy))

    def roi(self, name: str) -> Box:
        return clamp(self._scale(self.raw["rois"][name]), self.width, self.height)

    def button(self, name: str) -> Box:
        return self._scale(self.raw["buttons"][name])

    def row_part(self, name: str, icon_x: int, icon_y: int) -> Box:
        dx0, dy0, dx1, dy1 = self._scale(self.raw["row"][name])
        return icon_x + dx0, icon_y + dy0, icon_x + dx1, icon_y + dy1

    @property
    def dialog_icon_scales(self) -> list[float]:
        return list(self.raw.get("dialog_icon_scales", [1.0]))


def clamp(box: Box, width: int, height: int) -> Box:
    x0, y0, x1, y1 = box
    return max(x0, 0), max(y0, 0), min(x1, width), min(y1, height)


def inside(box: Box, width: int, height: int) -> bool:
    x0, y0, x1, y1 = box
    return x0 >= 0 and y0 >= 0 and x1 <= width and y1 <= height


def to_xywh(box: Box) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = box
    return x0, y0, x1 - x0, y1 - y0
