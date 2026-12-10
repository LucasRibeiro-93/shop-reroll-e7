"""Capture backends for the game's client area. Every backend returns a BGR (H, W, 3) uint8 frame.

- printwindow: PrintWindow(PW_CLIENTONLY | PW_RENDERFULLCONTENT). Works with the window behind others.
- mss:         copies the client rectangle from the screen. Needs the window actually on top/visible.
- wgc:         Windows Graphics Capture. Only implemented if Phase 0 shows printwindow returns black.

None of them works while the window is minimized (the game stops rendering).
"""
from __future__ import annotations

import ctypes

import numpy as np

from secret_shop_bot.core import win32
from secret_shop_bot.core.window import GameWindow


class CaptureError(RuntimeError):
    pass


class Capturer:
    name = "base"

    def __init__(self, window: GameWindow):
        self.window = window

    def _check(self) -> tuple[int, int]:
        if not self.window.exists():
            raise CaptureError("a janela do jogo foi fechada")
        if self.window.is_minimized():
            raise CaptureError("a janela do jogo está minimizada")
        w, h = self.window.client_size()
        if w <= 0 or h <= 0:
            raise CaptureError(f"área cliente inválida: {w}×{h}")
        return w, h

    def grab(self) -> np.ndarray:
        raise NotImplementedError

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class PrintWindowCapturer(Capturer):
    name = "printwindow"

    def grab(self) -> np.ndarray:
        w, h = self._check()
        u, g = win32.user32, win32.gdi32
        hdc_win = u.GetDC(self.window.hwnd)
        if not hdc_win:
            raise CaptureError(str(win32.last_error("GetDC")))
        memdc = hbmp = old = None
        try:
            memdc = g.CreateCompatibleDC(hdc_win)
            bmi = win32.BITMAPINFO()
            hdr = bmi.bmiHeader
            hdr.biSize = ctypes.sizeof(win32.BITMAPINFOHEADER)
            hdr.biWidth, hdr.biHeight = w, -h  # negative height = top-down rows
            hdr.biPlanes, hdr.biBitCount, hdr.biCompression = 1, 32, win32.BI_RGB
            bits = ctypes.c_void_p()
            hbmp = g.CreateDIBSection(memdc, ctypes.byref(bmi), win32.DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
            if not hbmp or not bits.value:
                raise CaptureError(str(win32.last_error("CreateDIBSection")))
            old = g.SelectObject(memdc, hbmp)
            if not u.PrintWindow(self.window.hwnd, memdc, win32.PW_CLIENTONLY | win32.PW_RENDERFULLCONTENT):
                raise CaptureError(str(win32.last_error("PrintWindow")))
            g.GdiFlush()
            buf = (ctypes.c_ubyte * (w * h * 4)).from_address(bits.value)
            return np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)[:, :, :3].copy()
        finally:
            if old:
                g.SelectObject(memdc, old)
            if hbmp:
                g.DeleteObject(hbmp)
            if memdc:
                g.DeleteDC(memdc)
            u.ReleaseDC(self.window.hwnd, hdc_win)


class MssCapturer(Capturer):
    name = "mss"

    def __init__(self, window: GameWindow):
        super().__init__(window)
        try:
            import mss
        except ImportError:
            raise CaptureError("capture.backend mss requer o pacote mss: pip install .[mss]") from None
        self._sct = mss.mss()

    def grab(self) -> np.ndarray:
        w, h = self._check()
        left, top = self.window.client_origin()
        shot = self._sct.grab({"left": left, "top": top, "width": w, "height": h})
        return np.asarray(shot)[:, :, :3].copy()  # BGRA -> BGR

    def close(self) -> None:
        self._sct.close()


class WgcCapturer(Capturer):
    name = "wgc"

    def __init__(self, window: GameWindow):
        raise CaptureError("capture.backend wgc ainda não foi implementado; só será feito se a Fase 0 "
                           "mostrar que printwindow retorna preto. Use printwindow ou mss")


BACKENDS = {c.name: c for c in (PrintWindowCapturer, MssCapturer, WgcCapturer)}


def create_capturer(name: str, window: GameWindow) -> Capturer:
    try:
        cls = BACKENDS[name]
    except KeyError:
        raise CaptureError(f"backend de captura desconhecido: {name}") from None
    return cls(window)
