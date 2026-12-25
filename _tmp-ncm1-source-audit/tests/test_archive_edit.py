"""本轮四项功能的核心逻辑：归档分组/打包/校验、单本编辑、列表筛选、上传失败导出。"""
from __future__ import annotations

import json
import shutil
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import ContentKind, LocationKind  # noqa: E402
from novelcloud.core.safety import Safety  # noqa: E402
from novelcloud.db.models import Book, BookContent, BookFile, FileLocation  # noqa: E402
from novelcloud.db.session import Database  # noqa: E402
from novelcloud.modules.archiver import ArchiveService, group_for_title  # noqa: E402
from novelcloud.modules.library import LibraryService  # noqa: E402
from novelcloud.modules import naming  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402
from novelcloud.modules.upload import UploadPipeline  # noqa: E402


@pytest.fixture()
def env(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    cfg = Config({"data_root": str(data), "min_free_gb": 0.2}, path=tmp_path / "config.json")
    cfg.save()
    cfg.ensure_dirs()
    db = Database(cfg.db_path)
    db.create_all()
    lib = LibraryService(db, RuleStore(cfg.dir("database") / "rules.json"))
    lib.library_root = cfg.dir("library")
    safety = Safety(cfg, db)

    class _Ctx:
        pass

    ctx = _Ctx()
    ctx.config = cfg
    ctx.db = db
    ctx.library = lib
    ctx.safety = safety
    ctx.library_root = cfg.dir("library")
    yield ctx
    db.close()


def _add_book(ctx, title: str, author: str, completion: str = "已完结", with_file: bool = True) -> dict:
    root = Path(ctx.library_root)
    folder = root / "刑侦"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{title}-{author}.txt"
    path = folder / name
    if with_file:
        path.write_text("第一章 开端\n正文正文正文\n", encoding="utf-8")
    with ctx.db.session() as s:
        book = Book(title=title, author=author, completion=completion, confirmed=True)
        s.add(book)
        s.flush()
        content = BookContent(book_id=book.book_id, kind=ContentKind.MAIN)
        s.add(content)
        s.flush()
        file_row = BookFile(
            content_id=content.content_id, format="txt", is_current=True,
            current_name=name, original_name=name,
            size=path.stat().st_size if with_file else 0,
        )
        s.add(file_row)
        s.flush()
        s.add(FileLocation(
            file_id=file_row.file_id, kind=LocationKind.LOCAL,
            path=str(path), state="local", size=file_row.size,
        ))
        return {"book_id": book.book_id, "file_id": file_row.file_id, "path": path}


# ---------- 功能 2：分组 ----------
@pytest.mark.parametrize("title,want", [
    ("八零年代", "B"),
    ("斗罗大陆", "D"),
    ("刑侦档案", "X"),
    ("六零年代", "L"),
    ("123", "#"),
    ("《无名》", "W"),   # 书名号等装饰字符跳过，按书名首字分组
    ("", "#"),
])
def test_group_for_title(title, want):
    assert group_for_title(title) == want


def test_archive_roundtrip_and_verify(env):
    service = ArchiveService(env)
    ok, why = service.available()
    assert ok, why

    a = _add_book(env, "八零年代", "作者甲")
    b = _add_book(env, "刑侦档案", "清韵小尸")
    # 现行归档走正常选中入口：不经过回收站，回收站书也不再进归档队列。
    result = service.archive_books([a["book_id"], b["book_id"]])
    assert len(result["archived"]) == 2, result
    assert Path(service.root(), "已完结", "B.zip").exists()
    assert Path(service.root(), "已完结", "X.zip").exists()
    assert Path(service.root(), "archive_index.json").exists()
    index = json.loads(Path(service.root(), "archive_index.json").read_text(encoding="utf-8"))
    assert {e["title"] for e in index["books"]} == {"八零年代", "刑侦档案"}

    # 包内索引能脱离软件读
    import zipfile
    with zipfile.ZipFile(Path(service.root(), "已完结", "B.zip")) as zf:
        inner = json.loads(zf.read("_包内索引.json").decode("utf-8"))
    assert inner["count"] == 1

    # 标记已清、包名记下，本地副本仍在 3 天保留期内
    with env.db.session() as s:
        book = s.get(Book, a["book_id"])
        assert book.needs_archive is False
        assert book.archive_name == "已完结/B.zip"
        loc = s.query(FileLocation).filter(
            FileLocation.file_id == a["file_id"], FileLocation.kind == LocationKind.LOCAL
        ).first()
        assert loc.state == "archive_pending_delete"
        assert loc.retain_until is not None
        archived = s.query(FileLocation).filter(
            FileLocation.file_id == a["file_id"], FileLocation.kind == LocationKind.ARCHIVE
        ).first()
        assert archived is not None and archived.note.endswith(".txt")
        local_path = Path(loc.path)
    assert local_path.exists()

    report = service.verify()
    assert not report["issues"], report["issues"]

    from novelcloud.modules.preview import read_head
    with env.db.session() as s:
        archived = s.query(FileLocation).filter(
            FileLocation.file_id == b["file_id"], FileLocation.kind == LocationKind.ARCHIVE
        ).first()
        package, inner = archived.path, archived.note
    head = read_head(package, "txt", archive_inner=inner)
    assert head["ok"] and "正文正文正文" in head["text"], head


def test_archive_cleanup_tmp_skips_active_package(env):
    """另一个任务正在写的临时包不能被清理；只清长时间没动的残留。"""
    import os
    import time

    service = ArchiveService(env)
    folder = Path(service.root(), "已完结")
    folder.mkdir(parents=True, exist_ok=True)
    active = folder / "B.111.222.deadbeef.tmp.zip"
    stale = folder / "B.333.444.feedface.tmp.zip"
    active.write_bytes(b"active")
    stale.write_bytes(b"stale")
    old = time.time() - 7 * 60 * 60
    os.utime(stale, (old, old))

    service.cleanup_tmp()
    assert active.exists()
    assert not stale.exists()


def test_archive_active_book_keeps_record(env):
    service = ArchiveService(env)
    a = _add_book(env, "八零年代", "作者甲")
    result = service.archive_books([a["book_id"]])
    assert result["archived"] == ["八零年代"], result
    assert a["path"].exists()
    with env.db.session() as s:
        book = s.get(Book, a["book_id"])
        assert book is not None and book.archive_name == "已完结/B.zip"
        assert s.query(FileLocation).filter(
            FileLocation.file_id == a["file_id"], FileLocation.kind == LocationKind.ARCHIVE
        ).count() == 1


def test_archive_cleanup_deletes_local_after_retention(env):
    service = ArchiveService(env)
    a = _add_book(env, "八零年代", "作者甲")
    env.library.trash_book(a["book_id"], env.safety, env.library_root)
    result = service.archive_books([a["book_id"]])
    assert result["archived"] == ["八零年代"], result

    with env.db.session() as s:
        loc = s.query(FileLocation).filter(
            FileLocation.file_id == a["file_id"], FileLocation.kind == LocationKind.LOCAL
        ).first()
        loc.retain_until = loc.retain_until - timedelta(days=10)
        local_path = Path(loc.path)

    cleaned = service.cleanup_archived_local()
    assert cleaned["files"] == 1, cleaned
    assert not local_path.exists()
    with env.db.session() as s:
        assert s.get(Book, a["book_id"]) is not None
        assert s.query(FileLocation).filter(
            FileLocation.file_id == a["file_id"], FileLocation.kind == LocationKind.ARCHIVE
        ).count() == 1


def test_trash_does_not_set_archive_flag_and_restore_clears(env):
    """现行口径：进回收站不再打「待归档」标记（避免把垃圾压进 ZIP 归档包）。"""
    item = _add_book(env, "八零年代", "作者甲")
    env.library.trash_book(item["book_id"], env.safety, env.library_root)
    rows = env.library.list_trash()
    assert rows and rows[0]["needs_archive"] is False
    env.library.restore_book(item["book_id"], env.safety, env.library_root)
    with env.db.session() as s:
        assert s.get(Book, item["book_id"]).needs_archive is False


# ---------- 功能 4：单本编辑 ----------
def test_update_book_info_renames_local_file(env):
    item = _add_book(env, "八零年代", "作者甲")
    result = env.library.update_book_info(
        item["book_id"], "九零年代", "作者乙", "已完结",
        safety=env.safety, rename_local=True,
    )
    assert result["title"] == "九零年代"
    assert result["local_exists"] is True
    new_path = item["path"].parent / naming.build_name("九零年代", "作者乙", [], ContentKind.MAIN, "txt")
    assert new_path.exists(), result["renamed"]
    assert not item["path"].exists()
    rows = [r for r in env.library.list_books() if r["book_id"] == item["book_id"]]
    assert rows and rows[0]["title"] == "九零年代" and rows[0]["author"] == "作者乙"


def test_update_book_info_without_local_file_only_changes_meta(env):
    item = _add_book(env, "八零年代", "作者甲")
    item["path"].unlink()
    result = env.library.update_book_info(
        item["book_id"], "九零年代", "作者乙", "未完结",
        safety=env.safety, rename_local=True,
    )
    assert result["local_exists"] is False
    assert result["renamed"] == []
    info = env.library.book_edit_info(item["book_id"])
    assert info["local_exists"] is False


def test_book_edit_info_reports_cloud_legacy_names(env):
    item = _add_book(env, "八零年代", "作者甲")
    with env.db.session() as s:
        s.add(FileLocation(file_id=item["file_id"], kind=LocationKind.CLOUD,
                           path="小说书库/已完结/八零年代-作者甲.txt", state="verified"))
    info = env.library.book_edit_info(item["book_id"])
    assert info["has_cloud"] is True
    assert info["cloud"][0]["path"].endswith("八零年代-作者甲.txt")


# ---------- 功能 3：搜索与筛选 ----------
def test_search_multi_keyword_and_filters(env):
    _add_book(env, "八零年代", "作者甲", "已完结")
    _add_book(env, "刑侦档案", "清韵小尸", "未完结")
    rows = env.library.list_books("八零 作者甲")
    assert [r["title"] for r in rows] == ["八零年代"]
    assert env.library.list_books("八零 清韵") == []
    rows = env.library.list_books("", filters={"completion": "未完结"})
    assert [r["title"] for r in rows] == ["刑侦档案"]


def test_list_books_reports_size_and_archive_state(env):
    item = _add_book(env, "八零年代", "作者甲")
    rows = env.library.list_books()
    row = rows[0]
    assert row["size"] == item["path"].stat().st_size
    assert row["local_missing"] is False
    assert row["archive"] == "未归档"
    env.library.trash_book(item["book_id"], env.safety, env.library_root)
    env.library.restore_book(item["book_id"], env.safety, env.library_root)
    with env.db.session() as s:
        s.get(Book, item["book_id"]).needs_archive = True
    row = env.library.list_books()[0]
    assert row["archive"] == "待归档"
    rows = env.library.list_books("", filters={"archive": "待归档"})
    assert rows and rows[0]["book_id"] == item["book_id"]
    # archived_ids 外部传入 → 已归档
    row = env.library.list_books(archived_ids={item["book_id"]})[0]
    assert row["archive"] == "待归档"  # needs_archive 优先
    with env.db.session() as s:
        s.get(Book, item["book_id"]).needs_archive = False
    row = env.library.list_books(archived_ids={item["book_id"]})[0]
    assert row["archive"] == "已归档"


def test_local_missing_detected(env):
    item = _add_book(env, "八零年代", "作者甲")
    item["path"].unlink()
    row = env.library.list_books()[0]
    assert row["local_missing"] is True
    assert row["size"] > 0          # 退回数据库里记的大小


# ---------- 功能 1：上传失败导出 ----------
def test_export_failed_copy_dedupes_names(env):
    pipeline = UploadPipeline(env)
    source = Path(env.library_root) / "八零年代-作者甲.txt"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("正文", encoding="utf-8")
    target_dir = Path(env.config.dir("upload_failed"))

    first = pipeline._export_failed_copy(source)
    second = pipeline._export_failed_copy(source)
    assert first == target_dir / "八零年代-作者甲.txt"
    assert second == target_dir / "八零年代-作者甲(1).txt"
    assert first.exists() and second.exists()
    assert source.exists()          # 原文件不动


def test_export_failed_copy_respects_config_dir(env, tmp_path):
    custom = tmp_path / "手动上传"
    env.config.update(export_failed_dir=str(custom))
    pipeline = UploadPipeline(env)
    source = Path(env.library_root) / "八零年代-作者甲.txt"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("正文", encoding="utf-8")
    out = pipeline._export_failed_copy(source)
    assert out is not None and out.parent == custom and custom.exists()


def test_export_skips_non_txt(env):
    pipeline = UploadPipeline(env)
    rar = Path(env.library_root) / "原始包.rar"
    rar.parent.mkdir(parents=True, exist_ok=True)
    rar.write_text("x", encoding="utf-8")
    assert pipeline._export_failed_copy(rar) is None
