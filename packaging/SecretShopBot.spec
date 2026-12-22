# PyInstaller: a interface (pywebview + WebView2) como SecretShopBot.exe, numa pasta (onedir), sem console.
# Gere com build_exe.bat (ou: python -m PyInstaller packaging/SecretShopBot.spec --noconfirm).
# O resultado fica em dist/SecretShopBot/; o build_exe.bat junta config.example.yaml, README e LICENSE.
from PyInstaller.utils.hooks import collect_submodules

ROOT = SPECPATH + "/.."

a = Analysis(
    [ROOT + "/packaging/gui_entry.py"],
    pathex=[ROOT],
    datas=[
        (ROOT + "/secret_shop_bot/assets", "secret_shop_bot/assets"),
        (ROOT + "/secret_shop_bot/gui/ui", "secret_shop_bot/gui/ui"),   # a página: HTML, CSS, JS, fontes
    ],
    # O detector é importado pelo nome (vision/base.py) e o mss só quando escolhido no config.
    hiddenimports=collect_submodules("secret_shop_bot", filter=lambda n: ".tools" not in n) + ["mss"],
    # tkinter: a interface não usa mais (só o Pillow puxaria). Qt/GTK/CEF: backends do pywebview fora do Windows.
    excludes=["pytest", "secret_shop_bot.tools", "rapidocr_onnxruntime", "pytesseract", "tkinter", "_tkinter",
              "PIL.ImageTk", "PyQt5", "PyQt6", "PySide2", "PySide6", "qtpy", "gi", "cefpython3"],
    noarchive=False,
)
# Vídeo (ffmpeg do OpenCV) e AVIF do Pillow não são usados: ~37 MB a menos.
a.binaries = [b for b in a.binaries
              if "opencv_videoio_ffmpeg" not in b[0] and not b[0].replace("\\", "/").startswith("PIL/_avif")]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SecretShopBot",
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="SecretShopBot", upx=False)
