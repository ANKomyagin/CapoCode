import sys
import asyncio
from pathlib import Path

# Чиним ошибку 'Fatal error on SSL transport' при выходе на Windows
if sys.platform.lower() == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

sys.path.insert(0, str(Path(__file__).parent))

from src.ui.app import CapoCodeUI

if __name__ == "__main__":
    app = CapoCodeUI()
    try:
        app.run()
    except (RuntimeError, OSError) as e:
        if "Event loop is closed" not in str(e) and "WinError 10038" not in str(e):
            raise
