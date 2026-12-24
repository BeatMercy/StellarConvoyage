"""开发/生产统一启动脚本：python backend/run.py"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from valuemeasure.__main__ import main  # noqa: E402

if __name__ == "__main__":
    main()
