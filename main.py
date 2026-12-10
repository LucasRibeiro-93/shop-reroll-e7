"""Launcher so the bot can be run from the project root / PyCharm. Same as `python -m secret_shop_bot`."""
import sys

from secret_shop_bot.main import main

if __name__ == "__main__":
    sys.exit(main())
