"""离屏渲染「待确认」列表页 + 「确认书籍」对话框（对照区 / 正则规则区）。"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication  # noqa: E402

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.modules.identify import identify  # noqa: E402
from novelcloud.modules.parsers import parse_novel  # noqa: E402
from novelcloud.ui.dialogs import ConfirmBookDialog  # noqa: E402
from novelcloud.ui.pages import ConfirmPage  # noqa: E402
from novelcloud.ui.theme import QSS, install_fonts  # noqa: E402

BODY = "风从舷边掠过，灯火在水面上拉出一条细线。\n他伸手按住灯罩，让它别再晃。\n\n"

SEEDS = [
    # (书名, 作者, 原始文件名, 正文额外行, 压缩包上下文)
    ("长夜行舟", "沈砚", "长夜行舟 - 沈砚.txt", "书名：长夜行舟\n作者：沈砚\n",
     {"archives": ["【社畜们扫文组】1-9月完结投票TOP（有Tag）(密码：DQ的冰淇淋名称三个字).zip"]}),
    ("雾港旧事", "", "雾港旧事(全三卷).txt", "", {"archives": ["1-9月完结投票TOP.zip"]}),
    ("孤灯渡", "陆迟", "《孤灯渡》作者：陆迟.txt", "", {}),
]


def seed_book(ctx: AppContext, work: Path, title: str, author: str, original: str,
              extra: str, context: dict) -> str:
    name = f"{title} - {author}.txt" if author else f"{title}.txt"
    path = work / "_待确认" / title / name
    path.parent.mkdir(parents=True, exist_ok=True)
    text = extra + "第一章 夜航\n" + BODY * 3 + "第二章 渡口\n" + BODY * 3 + "第三章 暗流\n" + BODY * 2
    path.write_text(text, encoding="utf-8")

    parse = parse_novel(path)
    ident = identify(path.name, parse, ctx.rules, "txt", context)
    book_id = ctx.library.create_book(
        title, author, "", ident.completion, ident.title_source, ident.author_source,
        True, "入库前确认：核对书名/作者/完结状态，确认后才进书库", ident.candidates,
    )
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    file_id = ctx.library.add_file(content_id, parse, ident, path, path.name,
                                   original_name=original, source_ref="", is_current=True)
    ctx.library.add_location(file_id, "local", str(path), state="pending")
    return book_id


def main() -> int:
    work = Path(sys.argv[1] if len(sys.argv) > 1 else r"F:\NCM\dev\shot_confirm\work")
    out = Path(sys.argv[2] if len(sys.argv) > 2 else r"D:\Apps\NovelCloudManager\界面预览")
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)

    cfg = Config({"data_root": str(work / "data"), "min_free_gb": 0.2}, path=work / "config.json")
    cfg.save()
    ctx = AppContext(cfg)
    ctx.vault.initialize("shot-pass")

    ids = [seed_book(ctx, work, *item) for item in SEEDS]

    app = QApplication([])
    app.setStyle("Fusion")
    install_fonts(app)
    app.setStyleSheet(QSS)

    page = ConfirmPage(ctx)
    page.resize(1100, 620)
    page.refresh()
    page.show()
    app.processEvents()
    target = out / "待确认界面.png"
    page.grab().save(str(target))
    print("shot:", target, "pending:", len(ctx.library.pending_books()))
    page.hide()

    detail = ctx.library.book_detail(ids[0])
    dialog = ConfirmBookDialog(detail)
    dialog.resize(900, 680)
    dialog.show()
    app.processEvents()
    target2 = out / "确认书籍（含原文档）.png"
    dialog.grab().save(str(target2))
    print("shot:", target2)
    dialog.hide()

    app.processEvents()
    ctx.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
