"""离屏冒烟：主窗口能起来、导航里有回收站页、能切换过去。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication  # noqa: E402

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.ui.main_window import MainWindow  # noqa: E402
from novelcloud.ui.theme import QSS, install_fonts  # noqa: E402

cfg = Config({"data_root": r"F:\NCM\dev\shot_trash\work\data"}, path=Path(r"F:\NCM\dev\shot_trash\work\config.json"))
ctx = AppContext(cfg)
ctx.vault.unlock("shot-pass")

app = QApplication([])
install_fonts(app)
app.setStyleSheet(QSS)
win = MainWindow(ctx)
win.resize(1200, 700)
win.show()
app.processEvents()

names = []
for row in range(win.nav.count()) if hasattr(win, "nav") else []:
    names.append(win.nav.item(row).text())
print("nav:", names)
for idx, name in enumerate(names):
    if "回收站" in name:
        win.nav.setCurrentRow(idx)
        app.processEvents()
        print("switched to:", name)
        break
else:
    print("!! 导航里没有回收站")
    raise SystemExit(3)

app.processEvents()
print("ok, current page:", type(win.stack.currentWidget()).__name__)
win.close()
ctx.shutdown()
