"""回收站：移入→可恢复、恢复后文件名不覆盖、彻底删除才真删文件、云端始终不动。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import LocationKind  # noqa: E402
from novelcloud.core.util import sha256_file  # noqa: E402

NOVEL = """第一章 夜航
风从舷边掠过，灯火在水面上拉出一条细线。

第二章 渡口
江面上没有一盏灯，只有水声。
"""


@pytest.fixture()
def ctx(tmp_path):
    cfg = Config(
        {"data_root": str(tmp_path / "data"), "min_free_gb": 0.2, "size_stable_seconds": 1,
         "confirm_before_library": False},
        path=tmp_path / "config.json",
    )
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    yield context
    context.shutdown()


def test_context_exposes_library_root(ctx):
    """UI 调用 trash_book/restore_book 时传的就是 ctx.library_root，少这个属性点一下就报错。"""
    assert Path(ctx.library_root) == ctx.config.dir("library")
    assert Path(ctx.library.library_root) == ctx.config.dir("library")
    # 按 UI 的写法真跑一遍
    book_id, _ = seed(ctx)
    result = ctx.library.trash_book(book_id, ctx.safety, ctx.library_root)
    assert result["moved"], result


def seed(ctx: AppContext, title: str = "待删之书", with_cloud: bool = True,
         needs_confirm: bool = False) -> tuple[str, Path]:
    lib_root = ctx.config.dir("library")
    folder = lib_root / title
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{title} - 佚名.txt"
    path.write_text(NOVEL, encoding="utf-8")

    from novelcloud.modules.identify import parse_filename
    from novelcloud.modules.parsers import parse_novel

    parse = parse_novel(path)
    ident = parse_filename(path.name, ctx.rules)
    book_id = ctx.library.create_book(title, "佚名", "", "已完结", needs_confirm=needs_confirm)
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    file_id = ctx.library.add_file(content_id, parse, ident, path, path.name,
                                   original_name=path.name, is_current=True)
    sha = sha256_file(path)
    ctx.library.set_file_sha(file_id, sha, path.stat().st_size)
    ctx.library.add_location(file_id, LocationKind.LOCAL, str(path), state="verified",
                             size=path.stat().st_size, sha256=sha)
    if with_cloud:
        ctx.library.add_location(file_id, LocationKind.CLOUD,
                                 f"小说书库/已完结/{path.name}", state="verified",
                                 size=path.stat().st_size)
    return book_id, path


def test_trash_moves_files_and_keeps_record(ctx):
    book_id, path = seed(ctx, "待删之书")
    result = ctx.library.trash_book(book_id, ctx.safety, ctx.config.dir("library"))

    assert result["moved"], result
    assert not path.exists(), "文件应已离开书库目录"
    assert len(ctx.library.list_trash()) == 1
    assert ctx.library.get_book(book_id) is not None, "数据库记录必须保留，否则无法恢复"
    assert not any(b["title"] == "待删之书" for b in ctx.library.list_books()), "书库列表不该显示"

    trash_file = Path(result["moved"][0])
    assert trash_file.exists()
    assert "_回收站" in str(trash_file)


def test_restore_puts_file_back(ctx):
    book_id, path = seed(ctx, "恢复之书")
    ctx.library.trash_book(book_id, ctx.safety, ctx.config.dir("library"))
    result = ctx.library.restore_book(book_id, ctx.safety, ctx.config.dir("library"))

    assert result["restored"], result
    restored = Path(result["restored"][0])
    assert restored.exists()
    assert restored.parent == path.parent
    assert restored.name == path.name
    assert ctx.library.get_book(book_id).deleted_at is None
    assert any(b["title"] == "恢复之书" for b in ctx.library.list_books())
    assert not ctx.library.list_trash()


def test_restore_never_overwrites(ctx):
    book_id, path = seed(ctx, "重名之书")
    ctx.library.trash_book(book_id, ctx.safety, ctx.config.dir("library"))
    # 回收站期间又放进来一个同名文件（书名目录可能已被清掉，先建回来）
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("新来的同名文件", encoding="utf-8")

    result = ctx.library.restore_book(book_id, ctx.safety, ctx.config.dir("library"))
    restored = Path(result["restored"][0])
    assert restored.exists() and restored.name != path.name
    assert path.read_text(encoding="utf-8") == "新来的同名文件", "原有同名文件不能被覆盖"


def test_purge_deletes_files_and_record(ctx):
    book_id, path = seed(ctx, "彻底删除之书")
    ctx.library.trash_book(book_id, ctx.safety, ctx.config.dir("library"))
    result = ctx.library.purge_book(book_id, ctx.safety, ctx.config.dir("library"))

    assert result["deleted_files"], result
    assert ctx.library.get_book(book_id) is None
    assert not any(p.exists() for p in Path(ctx.config.dir("library")).rglob("彻底删除之书*"))
    assert ctx.library.list_trash() == []


def test_trash_never_touches_cloud(ctx):
    book_id, _ = seed(ctx, "云端保留之书")
    ctx.library.trash_book(book_id, ctx.safety, ctx.config.dir("library"))
    detail = ctx.library.book_detail(book_id)
    clouds = [
        loc for content in detail["contents"] for f in content["files"]
        for loc in f["locations"] if loc["kind"] == "cloud"
    ]
    assert clouds, "云端记录必须还在"


def test_trashed_book_no_longer_blocks_import_task(ctx):
    book_id, _ = seed(ctx, "阻塞检查之书", needs_confirm=True)
    assert ctx.library.is_needs_confirm(book_id) is True
    ctx.library.trash_book(book_id, ctx.safety, ctx.config.dir("library"))
    assert ctx.library.is_needs_confirm(book_id) is False, "进了回收站的书不能继续卡住导入任务"


def test_trashed_book_not_in_upload_queue(ctx):
    book_id, _ = seed(ctx, "不排队之书", with_cloud=False)
    assert any(f["book_id"] == book_id for f in ctx.upload.pending_files())
    ctx.library.trash_book(book_id, ctx.safety, ctx.config.dir("library"))
    assert not any(f["book_id"] == book_id for f in ctx.upload.pending_files())


def test_trashed_files_not_auto_cleaned(ctx):
    """回收站里的文件即使云端已校验、保留期已过，也不能被自动清理删掉。"""
    from datetime import datetime, timedelta, timezone

    book_id, _ = seed(ctx, "勿自动清理之书")
    ctx.library.trash_book(book_id, ctx.safety, ctx.config.dir("library"))
    with ctx.db.session() as s:
        from novelcloud.db.models import FileLocation

        for loc in s.query(FileLocation).filter(FileLocation.kind == "local").all():
            loc.retain_until = datetime.now(timezone.utc) - timedelta(days=5)
            loc.state = "verified"      # 就算状态被改回已验证，也不能动回收站里的文件

    stats = ctx.cleanup.auto_clean()
    assert stats["files"] == 0
    assert ctx.library.list_trash()


def test_old_database_gets_trash_columns(tmp_path):
    """老库（books 表没有 deleted_at）启动后必须能自动补列，不能报 no such column。"""
    import sqlite3

    from novelcloud.db import Database

    db_path = tmp_path / "old.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE books (book_id VARCHAR(32) PRIMARY KEY, title VARCHAR(255), author VARCHAR(255),"
        " summary TEXT, series VARCHAR(255), completion VARCHAR(20), note TEXT,"
        " created_at DATETIME, updated_at DATETIME)"
    )
    conn.commit()
    conn.close()

    db = Database(db_path)
    db.create_all()
    with db.engine.connect() as conn:
        cols = [row[1] for row in conn.exec_driver_sql("PRAGMA table_info(books)")]
    db.close()
    assert "deleted_at" in cols
    assert "trash_reason" in cols


def test_trash_cloud_label_distinguishes_verified_and_trashed(ctx):
    """回收站云端列：在架正式目录=有、已软回收进网盘回收站=已收、无云端记录=-。"""
    b1, _ = seed(ctx, "正式目录那本")
    b2, _ = seed(ctx, "已回收那本")
    b3, _ = seed(ctx, "没传云端那本", with_cloud=False)
    for bid in (b1, b2, b3):
        ctx.library.trash_book(bid, ctx.safety, ctx.config.dir("library"))
    # 模拟 b2 的云端文件已被软回收进网盘回收站目录，b1 保持在架正式目录
    with ctx.db.session() as s:
        from novelcloud.db.models import BookContent, BookFile, FileLocation
        locs = (s.query(FileLocation)
                .join(BookFile, BookFile.file_id == FileLocation.file_id)
                .join(BookContent, BookContent.content_id == BookFile.content_id)
                .filter(BookContent.book_id == b2,
                        FileLocation.kind == LocationKind.CLOUD).all())
        for loc in locs:
            loc.state = "trashed"
    rows = {r["title"]: r["cloud"] for r in ctx.library.list_trash()}
    assert rows["正式目录那本"] == "有"
    assert rows["已回收那本"] == "已收"
    assert rows["没传云端那本"] == "-"
