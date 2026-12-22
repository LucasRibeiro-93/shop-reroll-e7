"""Ponto de entrada do SecretShopBot.exe (PyInstaller): o mesmo que python -m secret_shop_bot.gui."""
import runpy

runpy.run_module("secret_shop_bot.gui", run_name="__main__")
