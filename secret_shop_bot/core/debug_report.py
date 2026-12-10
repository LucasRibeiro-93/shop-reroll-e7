"""Debug bundle written when a session stops on an error: everything needed to diagnose it afterwards
without having been there. Folder: runs/<session>/errors/<time>_debug/."""
from __future__ import annotations

import json
import logging
import time
import traceback
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from secret_shop_bot.core.imageutil import save_frame

log = logging.getLogger(__name__)


class RingLog(logging.Handler):
    """Keeps the last N formatted log lines (DEBUG included) in memory for the report."""

    def __init__(self, capacity: int = 400):
        super().__init__(level=logging.DEBUG)
        self.lines: deque[str] = deque(maxlen=capacity)
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.lines.append(self.format(record))
        except Exception:
            pass


def to_plain(obj):
    if isinstance(obj, SimpleNamespace):
        return {k: to_plain(v) for k, v in vars(obj).items()}
    if isinstance(obj, dict):
        return {k: to_plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_plain(v) for v in obj]
    if isinstance(obj, (np.integer, np.floating)):
        return obj.item()
    if isinstance(obj, Path):
        return str(obj)
    return obj


def diagnose(detector, frame: np.ndarray) -> dict:
    """What the detector sees in a frame, with the numbers behind each decision."""
    out: dict = {}
    for name, fn in [("screen_kind", lambda: detector.screen_kind(frame)),
                     ("screen_scores", lambda: getattr(detector, "screen_scores")(frame)),
                     ("notification_visible", lambda: detector.notification_visible(frame)),
                     ("notification_candidates", lambda: getattr(detector, "notification_candidates")(frame)),
                     ("targets", lambda: [vars(d) for d in detector.find_targets(frame)]),
                     ("rows", lambda: [{"buy_box": d.buy_box, "available": d.available,
                                        "coin_score": d.confidence_template} for d in detector.find_rows(frame)])]:
        try:
            out[name] = to_plain(fn())
        except Exception as e:  # a diagnostic must never hide the original error
            out[name] = f"<erro: {e}>"
    return out


def annotate(frame: np.ndarray, diag: dict) -> np.ndarray:
    from PIL import Image, ImageDraw

    img = Image.fromarray(np.ascontiguousarray(frame[:, :, ::-1]))
    d = ImageDraw.Draw(img)
    for r in diag.get("rows") or []:
        if isinstance(r, dict):
            x, y, w, h = r["buy_box"]
            d.rectangle((x, y, x + w, y + h), outline=(0, 200, 255), width=2)
            d.text((x + 2, y - 12), f"linha {'1/1' if r['available'] else '0/1'} coin={r['coin_score']:.2f}",
                   fill=(0, 200, 255))
    for t in diag.get("targets") or []:
        if isinstance(t, dict):
            x, y, w, h = t["box"]
            color = (0, 255, 0) if t["available"] else (170, 170, 170)
            d.rectangle((x, y, x + w, y + h), outline=color, width=3)
            d.text((x + 4, y + 4), f"ALVO {t['name']} {t['confidence_template']:.2f}", fill=color)
    for c in diag.get("notification_candidates") or []:
        if isinstance(c, dict):
            color = (255, 0, 0) if c["is_notification"] else (255, 255, 0)
            d.rectangle((c["x"], c["y"], c["x"] + 84, c["y"] + 86), outline=color, width=3)
            d.text((c["x"], c["y"] + 88), f"{'NOTIF' if c['is_notification'] else 'linha'} {c['item']} "
                   f"{c['score']:.2f} coin={c['has_price_coin']} col={c['in_row_column']}", fill=color)
    d.text((8, 700), f"tela={diag.get('screen_kind')} notif={diag.get('notification_visible')}", fill=(255, 255, 0))
    return np.asarray(img)[:, :, ::-1]


def write_report(base_dir: Path, reason: str, frames: list[tuple[str, str, np.ndarray]], detector,
                 actions: list[str], log_lines: list[str], state: dict, cfg: SimpleNamespace,
                 exc: BaseException | None = None) -> Path:
    out = base_dir / f"{time.strftime('%Y-%m-%d_%H-%M-%S')}_debug"
    out.mkdir(parents=True, exist_ok=True)
    for i, (stamp, label, frame) in enumerate(frames):
        save_frame(frame, out / f"frame_{i:02d}_{stamp}_{label}.png")
    diag = diagnose(detector, frames[-1][2]) if frames else {}
    if frames:
        save_frame(annotate(frames[-1][2], diag), out / "ultimo_frame_anotado.png")
    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)) if exc else ""
    report = {"reason": reason, "traceback": tb, "state": to_plain(state), "diagnostics_last_frame": diag,
              "actions": actions, "config": to_plain(cfg)}
    (out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    (out / "log_recente.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    readme = [
        "RELATÓRIO DE ERRO DO BOT",
        "Envie esta pasta inteira para análise.",
        "",
        f"motivo: {reason}",
        f"estado: {json.dumps(to_plain(state), ensure_ascii=False, default=str)}",
        "",
        "o que o detector viu no último frame (ultimo_frame_anotado.png):",
        f"  tela: {diag.get('screen_kind')}  notas: {diag.get('screen_scores')}",
        f"  notificação visível: {diag.get('notification_visible')}",
        f"  candidatos a notificação: {diag.get('notification_candidates')}",
        f"  alvos: {diag.get('targets')}",
        f"  linhas (por moeda): {diag.get('rows')}",
        "",
        f"últimas ações ({len(actions)}):",
        *[f"  {a}" for a in actions],
        "",
        f"frames: {len(frames)} (frame_NN_<hora>_<rótulo>.png, do mais antigo ao mais recente)",
        "log completo dos últimos minutos: log_recente.txt | tudo em JSON: report.json",
    ]
    if tb:
        readme += ["", "traceback:", tb]
    (out / "LEIA-ME.txt").write_text("\n".join(readme) + "\n", encoding="utf-8")
    log.error("relatório de erro para análise: %s", out)
    return out
