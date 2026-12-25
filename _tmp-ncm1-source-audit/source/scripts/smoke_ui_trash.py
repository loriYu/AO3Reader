"""按真实点击路径回归：书库页选中全部 →「移入回收站」→ 回收站页恢复。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, r"D:\Apps\NovelCloudManager")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.ui import pages  # noqa: E402
from novelcloud.ui.pages import LibraryPage, TrashPage  # noqa: E402
from novelcloud.ui.theme import QSS, install_fonts  # noqa: E402

DATA = Path(r"F:\NCM\dev\shot_trash\work\data")
cfg = Config({"data_root": str(DATA), "min_free_gravity": 0}, path=Path(r"F:\NCM\dev\shot_trash\work\config.json"))
ctx = AppContext(cfg)
ctx.vault.unlock("shot-pass")

app = QApplication([])
install_fonts(app)
app.setStyleSheet(QSS)

# 弹窗一律自动“确定”
pages.QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
pages.QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
pages.QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)

lib = LibraryPage(ctx)
lib.refresh()
print("书库本数:", len(lib._rows))
if not lib._rows:
    raise SystemExit("演示库里没书，先跑 shot_trash.py")

lib.table.selectAll()
ids = lib._selected_book_ids()
print("选中:", len(ids))
lib._trash_selected()
print("移入后 书库:", len(ctx.library.list_books()), "回收站:", len(ctx.library.list_trash()))

trash = TrashPage(ctx)
trash.refresh()
print("回收站行数:", len(trash._rows))
trash.table.selectAll()
trash._restore()
print("恢复后 书库:", len(ctx.library.list_books()), "回收站:", len(ctx.library.list_trash()))
print("OK")
ctx.shutdown()
os._exit(0)
