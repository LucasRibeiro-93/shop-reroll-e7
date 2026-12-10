"""Phase 2: cut templates from source images according to assets/layout.yaml.

    python -m secret_shop_bot.tools.calibrate                 # (re)cut every template
    python -m secret_shop_bot.tools.calibrate --preview out.png  # also draw all boxes over a frame
    python -m secret_shop_bot.tools.calibrate --capture       # save a fresh client-area capture to use as a source

To recalibrate after a game update: capture the needed screens (--capture, or import_screenshots),
point the `source` entries in layout.yaml at them, fix the boxes, and run this again.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw

from secret_shop_bot.vision.layout import LAYOUT_PATH, TEMPLATES_DIR, Layout, load_layout_raw

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def cut_templates(layout_path: Path = LAYOUT_PATH, out_dir: Path = TEMPLATES_DIR) -> list[Path]:
    raw = load_layout_raw(str(layout_path))
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, spec in raw["templates"].items():
        src = PROJECT_ROOT / spec["source"]
        with Image.open(src) as img:
            ref = tuple(raw["reference_size"])
            if img.size != ref:
                raise SystemExit(f"{src}: {img.size}, esperado {ref}. Importe com import_screenshots primeiro")
            crop = img.convert("RGB").crop(tuple(spec["box"]))
        dst = out_dir / f"{name}.png"
        crop.save(dst)
        written.append(dst)
        print(f"{name:<22} {crop.size[0]:>3}×{crop.size[1]:<3} <- {spec['source']} {spec['box']}")
    return written


def cut_digit_templates(layout_path: Path = LAYOUT_PATH) -> list[Path]:
    """Digit templates for the balance reader, from the frames listed in layout.yaml balance_sources."""
    import cv2

    from secret_shop_bot.vision.balance import DIGITS_DIR, build_digit_templates, glyphs_for_training

    raw = load_layout_raw(str(layout_path))
    samples = []
    for source, (gold, sky) in raw.get("balance_sources", {}).items():
        frame = cv2.imread(str(PROJECT_ROOT / source), cv2.IMREAD_COLOR)
        if frame is None:
            raise SystemExit(f"{source}: imagem não encontrada")
        try:
            samples += glyphs_for_training(frame, (gold, sky), layout_path)
        except ValueError as e:
            raise SystemExit(f"{source}: {e}")
    written = build_digit_templates(samples, DIGITS_DIR)
    print(f"dígitos 0-9 ({len(samples)} amostras) -> {DIGITS_DIR}")
    return written


def preview(frame_path: Path, out: Path, layout_path: Path = LAYOUT_PATH) -> None:
    img = Image.open(frame_path).convert("RGB")
    lay = Layout.for_frame(*img.size, path=str(layout_path))
    d = ImageDraw.Draw(img)
    for name in lay.raw["rois"]:
        d.rectangle(lay.roi(name), outline=(255, 255, 0))
        d.text(lay.roi(name)[:2], name, fill=(255, 255, 0))
    for name in lay.raw["buttons"]:
        d.rectangle(lay.button(name), outline=(0, 255, 255))
        d.text(lay.button(name)[:2], name, fill=(0, 255, 255))
    img.save(out)
    print(f"preview -> {out}")


def capture(out_dir: Path) -> None:
    from secret_shop_bot.config import load_config
    from secret_shop_bot.core import win32
    from secret_shop_bot.core.capture import create_capturer
    from secret_shop_bot.core.imageutil import save_frame
    from secret_shop_bot.core.window import find_window

    cfg = load_config(PROJECT_ROOT / "config.yaml")
    win32.enable_dpi_awareness()
    win = find_window(cfg.window.title, cfg.window.title_match)
    with create_capturer(cfg.capture.backend, win) as cap:
        path = save_frame(cap.grab(), out_dir / f"capture_{time.strftime('%Y-%m-%d_%H%M%S')}.png")
    print(f"captura -> {path} (área cliente {win.client_size()})")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--preview", metavar="OUT.png", help="desenhar ROIs e botões sobre --frame")
    p.add_argument("--frame", default=str(PROJECT_ROOT / "tests/fixtures/shop_covenant_available.png"))
    p.add_argument("--capture", action="store_true", help="salvar uma captura do jogo em runs/calibration/")
    args = p.parse_args(argv)
    if args.capture:
        capture(PROJECT_ROOT / "runs" / "calibration")
        return 0
    cut_templates()
    cut_digit_templates()
    if args.preview:
        preview(Path(args.frame), Path(args.preview))
    return 0


if __name__ == "__main__":
    sys.exit(main())
