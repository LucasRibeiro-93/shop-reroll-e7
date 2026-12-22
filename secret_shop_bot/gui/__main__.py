"""python -m secret_shop_bot.gui. Started by run_gui.bat with pythonw (no console), or as SecretShopBot.exe,
so a crash at startup is shown in a message box and written to gui_erro.txt instead of vanishing."""
import os
import sys
import traceback
from pathlib import Path


def _run() -> int:
    if getattr(sys, "frozen", False):
        # SecretShopBot.exe: config.yaml, interface.json and runs/ live next to the .exe, wherever it was
        # started from (a shortcut can set another working folder).
        os.chdir(Path(sys.executable).parent)
    try:
        from secret_shop_bot.gui.app import main
        return main()
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 0
    except Exception:
        text = traceback.format_exc()
        Path("gui_erro.txt").write_text(text, encoding="utf-8")
        try:
            from tkinter import Tk, messagebox
            root = Tk()
            root.withdraw()
            messagebox.showerror("Secret Shop Bot", "A interface não conseguiu abrir.\n\n"
                                 f"{text.strip().splitlines()[-1]}\n\nDetalhes em gui_erro.txt")
            root.destroy()
        except Exception:
            pass
        return 1


sys.exit(_run())
