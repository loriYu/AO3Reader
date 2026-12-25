"""用真实演示书库验证「待确认」列表 + 含原文档的确认对话框。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication  # noqa: E402

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.ui.dialogs import ConfirmBookDialog  # noqa: E402
from novelcloud.ui.pages import ConfirmPage  # noqa: E402
from novelcloud.ui.theme import QSS, install_fonts  # noqa: E402


def main() -> int:
    data_root = sys.argv[1] if len(sys.argv) > 1 else r"F:\NCM\dev\shot_seed\data"
    out = Path(sys.argv[2] if len(sys.argv) > 2 else r"D:\Apps\NovelCloudManager\界面预览")
    out.mkdir(parents=True, exist_ok=True)

    app = QApplication([])
    app.setStyle("Fusion")
    install_fonts(app)
    app.setStyleSheet(QSS)

    ctx = AppContext(Config(
        {"data_root": data_root, "min_free_gb": 0.2},
        path=Path(r"F:\NCM\dev\shot_confirm_live_config.json"),
    ))
    if ctx.vault.initialized():
        ctx.vault.unlock("master123")
    ctx.start_services()

    books = ctx.library.list_books()
    print("books:", len(books))
    pending = ctx.library.pending_books()
    if not pending:
        target = books[0]
        ctx.library.flag_confirm(target["book_id"], "作者缺失；卷名不一致")
        pending = ctx.library.pending_books()
    print("pending:", [(b["title"], b.get("files")) for b in pending])

    page = ConfirmPage(ctx)
    page.resize(1200, 660)
    page.refresh()
    page.show()
    app.processEvents()
    page.grab().save(str(out / "待确认界面.png"))
    print("shot: 待确认界面.png")

    detail = ctx.library.book_detail(pending[0]["book_id"])
    print("detail files:", sum(len(c["files"]) for c in detail["contents"]))
    dialog = ConfirmBookDialog(detail)
    dialog.resize(900, 660)
    dialog.show()
    app.processEvents()
    dialog.grab().save(str(out / "确认书籍（含原文档）.png"))
    print("preview chars:", len(dialog.preview.toPlainText()))
    print("meta:", dialog.meta_label.text().splitlines()[0][:120])

    dialog.hide()
    page.hide()
    dialog.deleteLater()
    page.deleteLater()
    app.processEvents()
    ctx.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
