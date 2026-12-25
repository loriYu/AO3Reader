"""给界面截图造演示数据：网盘账户 + 一本多卷书 + 一本单卷书（密码均为占位符）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import ContentKind, LocationKind  # noqa: E402
from novelcloud.core.util import sha256_file  # noqa: E402
from novelcloud.modules.identify import Identity  # noqa: E402
from novelcloud.modules.parsers.txt import parse_txt  # noqa: E402
from novelcloud.db.models import BookContent, BookFile, FileLocation  # noqa: E402

work = Path(sys.argv[1] if len(sys.argv) > 1 else r"F:\NCM\dev\shot_seed")
ctx = AppContext(Config({"data_root": str(work), "min_free_gb": 0.2}, path=work / "config.json"))
if not ctx.vault.initialized():
    ctx.vault.initialize("master123")
else:
    ctx.vault.unlock("master123")

if not ctx.accounts.list_accounts():
    ctx.accounts.add("小蓝云盘（主）", "https://pan.example.cn/dav", "demo@example.com", "placeholder", role="primary")
    ctx.accounts.add("备用 WebDAV", "https://dav.example.cn/books", "demo", "placeholder", role="backup")


def ensure_book(title: str, author: str, completion: str = "已完结") -> str:
    for row in ctx.library.list_books():
        if row["title"] == title:
            return row["book_id"]
    return ctx.library.create_book(title, author, completion=completion)


def add_volume(book_id: str, label: str, text: str, seq: int, kind: str = ContentKind.MAIN) -> None:
    if any(c["label"] == label and c["kind"] == kind for c in ctx.merge.candidates(book_id)):
        return
    path = ctx.config.dir("library") / f"{label}.txt"
    path.write_text(text, encoding="utf-8")
    content_id = ctx.library.ensure_content(book_id, kind=kind, title=label, seq=seq)
    parsed = parse_txt(path)
    ident = Identity(kind=kind, volume_label=label, volume_index=seq)
    file_id = ctx.library.add_file(content_id, parsed, ident, path, current_name=path.name, original_name=path.name)
    size = path.stat().st_size
    digest = sha256_file(path)
    ctx.library.set_file_sha(file_id, digest, size)
    ctx.library.add_location(file_id, LocationKind.LOCAL, str(path), state="verified", size=size, sha256=digest)


def add_unreadable(book_id: str, label: str, seq: int) -> None:
    if any(c["label"] == label for c in ctx.merge.candidates(book_id)):
        return
    path = ctx.config.dir("library") / f"{label}.pdf"
    path.write_bytes(b"%PDF-1.4 demo")
    with ctx.db.session() as s:
        content = BookContent(book_id=book_id, kind=ContentKind.MAIN, seq=seq, title=label)
        s.add(content)
        s.flush()
        row = BookFile(content_id=content.content_id, format="pdf", is_current=True,
                       current_name=path.name, original_name=path.name)
        s.add(row)
        s.flush()
        s.add(FileLocation(file_id=row.file_id, kind=LocationKind.LOCAL, path=str(path), state="verified"))


book = ensure_book("长夜行舟", "沈砚")
add_volume(book, "第1卷 渡口", "第一章 雨夜渡口\n\n江面上没有一盏灯，只有水声。\n", 0)
add_volume(book, "第2卷 断桥", "第一章 断桥残雪\n\n他在桥头站了很久。\n", 1)
add_volume(book, "第3卷 归途", "第一章 归途\n\n船靠岸的时候天刚亮。\n", 2)
add_volume(book, "番外1 初见", "番外一 初见\n\n那年她十七岁。\n", 0, ContentKind.EXTRA)
add_volume(book, "番外2 十年后", "番外二 十年后\n\n十年后他们又路过同一座桥。\n", 1, ContentKind.EXTRA)
add_unreadable(book, "长夜行舟（扫描版）", 9)

single = ensure_book("单卷短篇", "佚名", "未完结")
add_volume(single, "正文", "第一章 开始\n\n短篇只有一章。\n", 0)

print("seed ok:", work)
