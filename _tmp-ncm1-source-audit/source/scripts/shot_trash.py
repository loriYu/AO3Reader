"""离屏渲染「书库列表（含移入回收站按钮）」与「回收站」页。"""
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
from novelcloud.constants import LocationKind  # noqa: E402
from novelcloud.core.util import sha256_file  # noqa: E402
from novelcloud.modules.identify import parse_filename  # noqa: E402
from novelcloud.modules.parsers import parse_novel  # noqa: E402
from novelcloud.ui.pages import LibraryPage, TrashPage  # noqa: E402
from novelcloud.ui.theme import QSS, install_fonts  # noqa: E402

BODY = "风从舷边掠过，灯火在水面上拉出一条细线。\n他伸手按住灯罩，让它别再晃。\n\n"
BOOKS = [
    ("长夜行舟", "沈砚", True, False),
    ("雾港旧事", "陆迟", True, True),
    ("孤灯渡", "佚名", False, True),
]


def seed(ctx: AppContext, work: Path, title: str, author: str, uploaded: bool,
         to_trash: bool) -> str:
    lib_root = ctx.config.dir("library")
    folder = lib_root / title
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{title} - {author}.txt" if author != "佚名" else f"{title}.txt"
    path = folder / name
    path.write_text(f"书名：{title}\n作者：{author}\n\n第一章 夜航\n" + BODY * 3, encoding="utf-8")

    parse = parse_novel(path)
    ident = parse_filename(path.name, ctx.rules)
    book_id = ctx.library.create_book(title, author if author != "佚名" else "", "", "已完结",
                                      "文件名", "文件名")
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    file_id = ctx.library.add_file(content_id, parse, ident, path, path.name,
                                   original_name=name, is_current=True)
    sha = sha256_file(path)
    ctx.library.set_file_sha(file_id, sha, path.stat().st_size)
    ctx.library.add_location(file_id, LocationKind.LOCAL, str(path), state="verified",
                             size=path.stat().st_size, sha256=sha)
    if uploaded:
        ctx.library.add_location(file_id, LocationKind.CLOUD, f"小说书库/已完结/{name}",
                                 state="verified", size=path.stat().st_size)
    if to_trash:
        ctx.library.trash_book(book_id, ctx.safety, lib_root, reason="不想要了")
    return book_id


def main() -> int:
    work = Path(sys.argv[1] if len(sys.argv) > 1 else r"F:\NCM\dev\shot_trash\work")
    out = Path(sys.argv[2] if len(sys.argv) > 2 else r"D:\Apps\NovelCloudManager\界面预览")
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)

    cfg = Config({"data_root": str(work / "data"), "min_free_gb": 0.2}, path=work / "config.json")
    cfg.save()
    ctx = AppContext(cfg)
    ctx.vault.initialize("shot-pass")

    for item in BOOKS:
        seed(ctx, work, *item)

    app = QApplication([])
    app.setStyle("Fusion")
    install_fonts(app)
    app.setStyleSheet(QSS)

    page = LibraryPage(ctx)
    page.resize(1180, 620)
    page.refresh()
    page.show()
    app.processEvents()
    target = out / "书库界面.png"
    page.grab().save(str(target))
    print("shot:", target, "books:", len(ctx.library.list_books()), "trash:", len(ctx.library.list_trash()))
    page.hide()

    trash = TrashPage(ctx)
    trash.resize(1180, 560)
    trash.refresh()
    trash.show()
    app.processEvents()
    target2 = out / "回收站.png"
    trash.grab().save(str(target2))
    print("shot:", target2)
    trash.hide()

    app.processEvents()
    ctx.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
