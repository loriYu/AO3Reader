"""离屏渲染「合并多卷 / 番外」对话框，用于交付截图。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication  # noqa: E402

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.ui.pages import MergeDialog  # noqa: E402
from novelcloud.ui.theme import QSS, install_fonts  # noqa: E402


def main() -> int:
    data_root = Path(sys.argv[1] if len(sys.argv) > 1 else r"F:\NCM\dev\shot_seed")
    out_dir = Path(sys.argv[2] if len(sys.argv) > 2 else r"F:\NCM\dev\shots")
    out_dir.mkdir(parents=True, exist_ok=True)
    title = sys.argv[3] if len(sys.argv) > 3 else "长夜行舟"

    app = QApplication([])
    app.setStyle("Fusion")
    print("font:", install_fonts(app))
    app.setStyleSheet(QSS)
    ctx = AppContext(Config({"data_root": str(data_root), "min_free_gb": 0.2}, path=data_root / "config.json"))
    if ctx.vault.initialized():
        ctx.vault.unlock("master123")

    book_id = next((row["book_id"] for row in ctx.library.list_books() if row["title"] == title), "")
    if not book_id:
        print("找不到演示书：", title)
        return 1

    dialog = MergeDialog(ctx, book_id)
    dialog.resize(1000, 640)
    dialog.show()
    app.processEvents()
    dialog.grab().save(str(out_dir / "合并多卷界面.png"))
    print("shot: 合并多卷界面")
    dialog.hide()
    ctx.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
