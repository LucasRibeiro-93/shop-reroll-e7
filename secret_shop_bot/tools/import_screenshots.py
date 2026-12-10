"""Turn hand-made window screenshots into client-area frames usable as fixtures/calibration sources.

Screenshots taken with the Windows snipping tool include the light title bar and are cropped by hand,
so they come out ~1280×745. This strips the leading bright rows (title bar) and resizes to the
reference client size. Images shorter than half the reference height (e.g. a single row crop) are
copied unchanged.

    python -m secret_shop_bot.tools.import_screenshots docs/screenshots/a.png=shop_top tests/fixtures
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image

TITLE_BAR_MIN_BRIGHTNESS = 200


def strip_title_bar(rgb: np.ndarray) -> np.ndarray:
    rows = rgb.reshape(rgb.shape[0], -1).mean(axis=1)
    top = 0
    while top < len(rows) and rows[top] > TITLE_BAR_MIN_BRIGHTNESS:
        top += 1
    return rgb[top:]


def normalize(path: Path, size: tuple[int, int] = (1280, 720)) -> Image.Image:
    with Image.open(path) as img:
        rgb = np.asarray(img.convert("RGB"))
    if rgb.shape[0] < size[1] // 2:  # a partial crop (e.g. one list row), not a full window
        return Image.fromarray(rgb)
    game = strip_title_bar(rgb)
    return Image.fromarray(game).resize(size, Image.LANCZOS)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("items", nargs="+", help="SRC=NAME pares, seguidos da pasta de saída")
    p.add_argument("--size", default="1280x720")
    args = p.parse_args(argv)
    *pairs, out = args.items
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    size = tuple(int(v) for v in args.size.lower().split("x"))
    for pair in pairs:
        src, _, name = pair.partition("=")
        img = normalize(Path(src), size)
        dst = out / f"{name or Path(src).stem}.png"
        img.save(dst)
        print(f"{src} -> {dst} {img.size}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
