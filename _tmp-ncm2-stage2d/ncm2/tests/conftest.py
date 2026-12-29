"""pytest 引导：把 src 与工程根加入导入路径。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
TESTS = Path(__file__).resolve().parent
for p in (str(SRC), str(ROOT), str(TESTS)):
    if p not in sys.path:
        sys.path.insert(0, p)
