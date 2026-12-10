"""Phase 0 feasibility spike: which capture backend works and whether the game accepts PostMessage.

Run with the game open on the Secret Shop screen (window visible, not minimized):

    python -m secret_shop_bot.tools.spike_input                       # capture only
    python -m secret_shop_bot.tools.spike_input --occluded            # + capture while covered by another window
    python -m secret_shop_bot.tools.spike_input --click 0.97,0.04     # + PostMessage click on a HARMLESS element
    python -m secret_shop_bot.tools.spike_input --scroll 0.65,0.55    # + wheel and drag on the item list

Points are normalized (0–1) relative to the client area. NEVER point --click at Refresh or Buy.
Results (images + report.txt) go to runs/spike_<timestamp>/.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from secret_shop_bot.core import win32
from secret_shop_bot.core.capture import CaptureError, create_capturer
from secret_shop_bot.core.coords import parse_point, px_to_norm
from secret_shop_bot.core.imageutil import crop_norm, frame_diff, is_black, save_frame
from secret_shop_bot.core.input import PostMessageInput
from secret_shop_bot.core.window import WindowError, find_window

LIST_ROI = (0.33, 0.13, 0.98, 1.0)  # plan 4.1
SETTLE_S = 1.2


class Report:
    def __init__(self, out: Path):
        self.out = out
        self.lines: list[str] = []

    def __call__(self, text: str = "") -> None:
        print(text)
        self.lines.append(text)

    def save(self) -> Path:
        path = self.out / "report.txt"
        path.write_text("\n".join(self.lines) + "\n", encoding="utf-8")
        return path


def confirm(question: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    return input(f"{question} [s/N] ").strip().lower() in ("s", "sim", "y", "yes")


def test_capture(win, out: Path, say: Report, suffix: str = "") -> dict[str, object]:
    results: dict[str, object] = {}
    for name in ("printwindow", "mss"):
        try:
            with create_capturer(name, win) as cap:
                t0 = time.perf_counter()
                frame = cap.grab()
                ms = (time.perf_counter() - t0) * 1000
        except CaptureError as e:
            say(f"  {name:<12} FALHOU: {e}")
            results[name] = None
            continue
        black = is_black(frame)
        path = save_frame(frame, out / f"capture_{name}{suffix}.png")
        say(f"  {name:<12} {frame.shape[1]}×{frame.shape[0]}  {ms:6.1f} ms  "
            f"média={frame.mean():5.1f}  {'PRETA/VAZIA' if black else 'ok'}  -> {path.name}")
        results[name] = None if black else frame
    return results


def countdown(message: str, seconds: int) -> None:
    """Wait without needing the keyboard: the user may be busy in the game window (which takes focus)."""
    print(f"\n{message}")
    for left in range(seconds, 0, -1):
        print(f"  {left}...", end=" ", flush=True)
        time.sleep(1)
    print()


def pick_point(win, what: str, seconds: int = 6, attempts: int = 3) -> tuple[float, float] | None:
    """Read the mouse position after a countdown. Only HOVER: no click and no Enter needed."""
    for _ in range(attempts):
        countdown(f"Passe o mouse (SEM clicar) sobre {what}. A posição é lida em {seconds}s.", seconds)
        pos = win.cursor_in_client()
        if pos is None:
            print("  O mouse não estava dentro da área do jogo. Vamos de novo.")
            continue
        w, h = win.client_size()
        nx, ny = px_to_norm(*pos, w, h)
        print(f"  pixel {pos} -> {nx:.3f},{ny:.3f}")
        return nx, ny
    print("  Desisti de ler a posição; esse teste será pulado.")
    return None


def list_shift(before, after, roi=LIST_ROI, max_shift: int = 400) -> tuple[int, float, float]:
    """How many pixels the list content moved vertically (positive = moved up, i.e. scrolled down).

    Mean pixel difference is a bad scroll signal here: the merchant animation and chat banners
    change the frame on their own. Instead find the vertical offset that best re-aligns the list.
    Returns (shift, residual at that shift, residual at zero shift)."""
    import numpy as np

    a = crop_norm(before, *roi).astype(np.float32)
    b = crop_norm(after, *roi).astype(np.float32)
    h = a.shape[0]

    def residual(s: int) -> float:
        if s >= 0:
            return float(np.abs(a[s:] - b[:h - s]).mean())
        return float(np.abs(a[:h + s] - b[-s:]).mean())

    zero = residual(0)
    best = min(range(-max_shift, max_shift + 1, 2), key=residual)
    return best, residual(best), zero


def scrolled(before, after) -> tuple[bool, int]:
    shift, res, zero = list_shift(before, after)
    return abs(shift) >= 10 and res < zero * 0.7, shift


def changed(before, after, roi, noise: float) -> tuple[bool, float]:
    d = frame_diff(crop_norm(before, *roi), crop_norm(after, *roi))
    return d > max(2.0, 3 * noise), d


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--title", default="Epic Seven")
    p.add_argument("--contains", action="store_true", help="casar o título por substring em vez de exato")
    p.add_argument("--out", default="runs")
    p.add_argument("--occluded", action="store_true", help="testar captura com a janela coberta por outra")
    p.add_argument("--click", metavar="NX,NY|pick",
                   help="clique PostMessage num elemento INOFENSIVO (ex.: botão '?'); 'pick' = apontar com o mouse")
    p.add_argument("--scroll", metavar="NX,NY|pick",
                   help="ponto dentro da lista de itens para testar wheel e drag; 'pick' = apontar com o mouse")
    p.add_argument("--notches", type=int, default=3, help="passos de wheel no teste de scroll")
    p.add_argument("--drag-fraction", type=float, default=0.25, help="distância do drag (fração da altura)")
    p.add_argument("--yes", action="store_true", help="não pedir confirmação antes de enviar input")
    args = p.parse_args(argv)

    try:
        click_pt = parse_point(args.click) if args.click and args.click != "pick" else None
        scroll_pt = parse_point(args.scroll) if args.scroll and args.scroll != "pick" else None
    except ValueError as e:
        p.error(str(e))

    out = Path(args.out) / f"spike_{time.strftime('%Y-%m-%d_%H%M%S')}"
    out.mkdir(parents=True, exist_ok=True)
    say = Report(out)

    say(f"DPI awareness: {win32.enable_dpi_awareness()}")
    try:
        win = find_window(args.title, "contains" if args.contains else "exact")
    except WindowError as e:
        say(f"ERRO: {e}")
        return 1
    w, h = win.client_size()
    say(f"Janela: 0x{win.hwnd:X} '{win.title}'  área cliente {w}×{h}  "
        f"minimizada={win.is_minimized()}  em foco={win.is_foreground()}")
    kids = win.children()
    say(f"Janelas filhas: {len(kids)}")
    for hwnd, cls, title in kids[:10]:
        say(f"  0x{hwnd:X} class='{cls}' title='{title}'")
    if win.is_minimized():
        say("ERRO: restaure a janela do jogo (minimizada não renderiza).")
        say.save()
        return 1

    if args.click == "pick":
        click_pt = pick_point(win, "o botão INOFENSIVO para o teste de clique (ex.: '?'; NUNCA Refresh/Buy)")
    if args.scroll == "pick":
        scroll_pt = pick_point(win, "o meio da LISTA de itens (para o teste de scroll)")
    for label, pt in (("--click", click_pt), ("--scroll", scroll_pt)):
        if pt:
            say(f"Ponto {label}: {pt[0]:.3f},{pt[1]:.3f}")

    # Ask every question now, while this window still has keyboard focus. From here on the user may
    # interact with the game (cover it, close a popup), so nothing below waits for a key press.
    print()
    if click_pt and not confirm(f"O ponto do clique ({click_pt[0]:.3f},{click_pt[1]:.3f}) é um elemento "
                                "INOFENSIVO (não é Refresh nem Buy)?", args.yes):
        say("Teste de clique pulado pelo usuário")
        click_pt = None
    if scroll_pt and not confirm("Enviar wheel e drag no ponto da lista?", args.yes):
        say("Teste de scroll pulado pelo usuário")
        scroll_pt = None
    print("\nA partir daqui não precisa mais do teclado: siga as contagens regressivas.")

    say("\n[1] Captura (janela como está agora)")
    caps = test_capture(win, out, say)
    if args.occluded:
        countdown("Cubra a janela do jogo com outra janela (pode ser esta, NÃO minimize o jogo). "
                  "Captura em 10s.", 10)
        say("\n[1b] Captura com a janela coberta")
        occ = test_capture(win, out, say, "_occluded")
        for name in ("printwindow", "mss"):
            if caps.get(name) is not None and occ.get(name) is not None:
                d = frame_diff(caps[name], occ[name])
                verdict = "igual à visível (funciona coberta)" if d < 10 else "DIFERENTE (provavelmente capturou a outra janela)"
                say(f"  {name:<12} diferença vs. visível = {d:5.1f} -> {verdict}")
        countdown("Descubra a janela do jogo (deixe a tela do Secret Shop visível). Continua em 8s.", 8)

    backend = next((n for n in ("printwindow", "mss") if caps.get(n) is not None), None)
    if backend is None:
        say("\nNenhum backend de captura funcionou; não dá para avaliar o input. Pare aqui.")
        say(f"\nRelatório: {say.save()}")
        return 1
    cap = create_capturer(backend, win)
    inp = PostMessageInput(win)

    def grab_pair_noise() -> float:
        a = cap.grab()
        time.sleep(SETTLE_S)
        b = cap.grab()
        return frame_diff(a, b)

    results: dict[str, str] = {}
    if click_pt or scroll_pt:
        noise = grab_pair_noise()
        say(f"\nRuído sem input (animações) em {SETTLE_S}s: diferença média {noise:.2f} (captura via {backend})")

    if click_pt:
        x, y = win.norm_to_client(*click_pt)
        say(f"\n[2] Clique PostMessage em ({click_pt[0]:.3f}, {click_pt[1]:.3f}) = pixel ({x}, {y})")
        before = cap.grab()
        inp.click(x, y)
        time.sleep(SETTLE_S)
        after = cap.grab()
        save_frame(before, out / "click_before.png")
        save_frame(after, out / "click_after.png")
        ok, d = changed(before, after, (0, 0, 1, 1), noise)
        say(f"  diferença na tela inteira = {d:.2f} -> {'REAGIU' if ok else 'sem reação'}")
        results["click"] = "sim" if ok else "não"
        if ok:
            countdown("Feche no jogo o que o clique abriu (ex.: a ajuda do '?') e volte para a lista. "
                      "O próximo passo começa em 10s.", 10)

    if scroll_pt:
        x, y = win.norm_to_client(*scroll_pt)
        say(f"\n[3] Scroll na lista em ({scroll_pt[0]:.3f}, {scroll_pt[1]:.3f}) = pixel ({x}, {y})")
        before = cap.grab()
        inp.wheel(x, y, -args.notches)
        time.sleep(SETTLE_S)
        after = cap.grab()
        save_frame(before, out / "wheel_before.png")
        save_frame(after, out / "wheel_after.png")
        ok, shift = scrolled(before, after)
        say(f"  wheel ({args.notches} passos para baixo): lista moveu {shift}px -> {'ROLOU' if ok else 'sem reação'}")
        if not ok:
            say("    (se a lista já estava no FIM, ela não tem como descer: repita com a lista no meio)")
        # Always scroll back up, and check that direction too (needed to return to the top of the list).
        before_up = cap.grab()
        inp.wheel(x, y, args.notches)
        time.sleep(SETTLE_S)
        after_up = cap.grab()
        save_frame(after_up, out / "wheel_up_after.png")
        ok_up, shift_up = scrolled(before_up, after_up)
        say(f"  wheel ({args.notches} passos para cima): lista moveu {shift_up}px -> {'ROLOU' if ok_up else 'sem reação'}")
        if not ok_up:
            say("    (se a lista já estava no TOPO, ela não tem como subir: repita com a lista no meio)")
        results["wheel"] = "sim" if ok or ok_up else "não"
        if args.notches and (ok or ok_up):
            px = abs(shift if ok else shift_up) / args.notches
            say(f"  ≈ {px:.0f}px por passo de wheel")

        dy = int(h * args.drag_fraction / 2)
        y0, y1 = min(y + dy, h - 2), max(y - dy, 1)
        before = cap.grab()
        inp.drag(x, y0, x, y1)  # drag up -> list scrolls down
        time.sleep(SETTLE_S)
        after = cap.grab()
        save_frame(before, out / "drag_before.png")
        save_frame(after, out / "drag_after.png")
        ok, shift = scrolled(before, after)
        say(f"  drag ({y0}->{y1}): lista moveu {shift}px -> {'ROLOU' if ok else 'sem reação'}")
        if not ok:
            say("    (inconclusivo se a lista já estava no FIM)")
        results["drag"] = "sim" if ok else "não"
        if ok:
            inp.drag(x, y1, x, y0)
            time.sleep(SETTLE_S)
    cap.close()

    say("\n=== Recomendação para config.yaml ===")
    say(f"capture.backend: {backend}"
        + ("" if args.occluded else "   (rode com --occluded para confirmar que funciona com a janela coberta)"))
    if not results:
        say("input: não testado (use --click e/ou --scroll)")
    else:
        accepted = any(v == "sim" for v in results.values())
        say(f"input.backend: {'postmessage' if accepted else 'mouse_borrow (o jogo ignorou PostMessage)'}")
        if "wheel" in results or "drag" in results:
            method = "wheel" if results.get("wheel") == "sim" else "drag" if results.get("drag") == "sim" else "nenhum funcionou"
            say(f"input.scroll_method: {method}")
    say("Confira as imagens antes/depois na pasta para validar os números.")
    say(f"\nRelatório: {say.save()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
