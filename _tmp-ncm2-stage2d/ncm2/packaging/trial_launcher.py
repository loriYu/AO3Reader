# -*- coding: utf-8 -*-
"""隔离试用形态打包入口（仅构建期使用）。

固定装配隔离试用链：不经过生产形态路由，不读取 NCM2_RUNTIME_MODE；
独立 SQLite / Library / Archive / Temp 全部落在试用根目录。
"""
from __future__ import annotations

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from ncm2.ui.trial_app import run_trial  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(run_trial([]))
