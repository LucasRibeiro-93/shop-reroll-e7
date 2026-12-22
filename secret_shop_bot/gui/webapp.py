"""The window: ui/index.html in a native window (pywebview + Edge WebView2), talking to the Controller.

The page calls window.pywebview.api.<method>(); each call runs on its own thread, so the Controller locks.
"""
from __future__ import annotations

import argparse
import ctypes
import logging
import sys
from pathlib import Path

from secret_shop_bot.gui.controller import Controller

UI_DIR = Path(__file__).resolve().parent / "ui"
log = logging.getLogger("secret_shop_bot")


class Api:
    """What the page may call. Only methods: pywebview exposes public attributes too, so state is private."""

    def __init__(self, controller: Controller):
        self._c = controller

    def initial(self):
        return self._c.initial()

    def poll(self, since=0, form=None):
        if form is not None:
            self._c.set_form(form)
        return self._c.poll(int(since or 0))

    def start(self, step, form):
        return self._c.start(step, form)

    def confirm(self, choice):
        self._c.answer_confirm(choice)

    def pause(self):
        self._c.pause()

    def stop(self):
        self._c.stop()

    def save(self, form):
        return self._c.save(form)

    def open(self, what):
        self._c.open(what)

    def image(self):
        return self._c.image()

    def art(self):
        return self._c.art()

    def close(self, stop_and_close):
        self._c.answer_close(bool(stop_and_close))

    def copy(self, text):
        return copy_to_clipboard(str(text))


def copy_to_clipboard(text: str) -> bool:
    """Win32 clipboard (navigator.clipboard is not available to a page loaded from disk)."""
    k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
    k32.GlobalAlloc.restype = ctypes.c_void_p
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    u32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    data = text.encode("utf-16-le") + b"\x00\x00"
    if not u32.OpenClipboard(None):
        return False
    try:
        u32.EmptyClipboard()
        h = k32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        ctypes.memmove(k32.GlobalLock(h), data, len(data))
        k32.GlobalUnlock(h)
        return bool(u32.SetClipboardData(13, h))  # CF_UNICODETEXT
    finally:
        u32.CloseClipboard()


def message_box(text: str, title: str = "Secret Shop Bot") -> None:
    ctypes.windll.user32.MessageBoxW(None, text, title, 0x10)  # MB_ICONERROR


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="secret-shop-bot-gui", description="Interface do Secret Shop Bot")
    p.add_argument("--config", default="config.yaml", help="caminho do config.yaml")
    p.add_argument("--debug", action="store_true", help="abre as ferramentas do navegador (F12)")
    args = p.parse_args(argv)

    import webview

    from secret_shop_bot.config import ConfigError, load_config
    from secret_shop_bot.core import win32

    win32.enable_dpi_awareness()  # before any window exists, so the game's coordinates are physical pixels
    try:
        cfg = load_config(args.config)
    except ConfigError as e:
        message_box(f"O arquivo de configuração tem um problema:\n\n{e}")
        return 2

    holder = {}
    controller = Controller(cfg, args.config, on_quit=lambda: holder["window"].destroy())
    window = webview.create_window(
        "Secret Shop Bot", url=str(UI_DIR / "index.html"), js_api=Api(controller),
        width=1360, height=900, min_size=(1100, 720), background_color="#0F141B", text_select=True,
    )
    holder["window"] = window
    window.events.closing += lambda: controller.request_close()
    try:
        webview.start(gui="edgechromium", debug=args.debug, private_mode=True, http_server=True)
    except Exception as e:  # noqa: BLE001 - most often: WebView2 missing
        log.exception("a janela não abriu")
        message_box("A janela não abriu. Ela usa o Microsoft Edge WebView2, que já vem no Windows 11 e na maioria "
                    "dos Windows 10 atualizados. Se faltar, instale o \"Evergreen Bootstrapper\" em "
                    f"https://developer.microsoft.com/microsoft-edge/webview2/\n\n{type(e).__name__}: {e}")
        return 1
    finally:
        controller.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
