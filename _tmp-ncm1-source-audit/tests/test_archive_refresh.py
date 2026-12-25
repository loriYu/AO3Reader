"""归档条目按当前库元数据回刷：dry_run 报差异，实刷替换包内条目。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import ContentKind, LocationKind  # noqa: E402
from novelcloud.core.safety import Safety  # noqa: E402
from novelcloud.db.models import Book, BookContent, BookFile, FileLocation  # noqa: E402
from novelcloud.db.session import Database  # noqa: E402
from novelcloud.modules.archiver import ArchiveService  # noqa: E402
from novelcloud.modules.library import LibraryService  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402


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


def _add_book(ctx, title: str, body: str = "第一章 开端\n他推开门，外面正下着雨。\n") -> dict:
    folder = Path(ctx.library_root) / "刑侦"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{title}-作者.txt"
    path = folder / name
    path.write_text(body, encoding="utf-8")
    with ctx.db.session() as s:
        book = Book(title=title, author="作者", completion="已完结", confirmed=True)
        s.add(book)
        s.flush()
        content = BookContent(book_id=book.book_id, kind=ContentKind.MAIN)
        s.add(content)
        s.flush()
        file_row = BookFile(
            content_id=content.content_id, format="txt", is_current=True,
            current_name=name, original_name=name, size=path.stat().st_size,
        )
        s.add(file_row)
        s.flush()
        s.add(FileLocation(
            file_id=file_row.file_id, kind=LocationKind.LOCAL,
            path=str(path), state="local", size=file_row.size,
        ))
        return {"book_id": book.book_id, "file_id": file_row.file_id, "path": path}


def test_refresh_detects_completion_change_and_replaces(env):
    svc = ArchiveService(env)
    item = _add_book(env, "八零年代")
    env.library.trash_book(item["book_id"], env.safety, env.library_root)
    svc.archive_books([item["book_id"]])

    # 库里把完结状态改成未完结 → 归档条目滞后
    with env.db.session() as s:
        s.get(Book, item["book_id"]).completion = "未完结"

    preview = svc.refresh_entries(dry_run=True)
    assert preview["total"] == 1
    assert preview["changed"] == 1
    assert "completion" in preview["samples"][0]["diff"]

    report = svc.refresh_entries(dry_run=False)
    assert report["replaced"] == 1
    assert report["failed"] == []


def test_refresh_in_sync_when_unchanged(env):
    svc = ArchiveService(env)
    item = _add_book(env, "刑侦档案")
    env.library.trash_book(item["book_id"], env.safety, env.library_root)
    svc.archive_books([item["book_id"]])

    report = svc.refresh_entries(dry_run=True)
    assert report["changed"] == 0
    assert report["in_sync"] == 1


RESTORE_BODY = (
    "第一章 开端\n"
    "他推开门，外面正下着瓢泼大雨。\n"
    "群⑥⑧45⑦⑥4⑨5更多好看小说\n"
    "次日清晨，山间薄雾还没散尽。\n"
)


def test_restore_to_local_recovers_archived_file(env):
    svc = ArchiveService(env)
    item = _add_book(env, "取回本", RESTORE_BODY)
    svc.archive_books([item["book_id"]])

    # 删掉本地实体，模拟保留期过后本地缺失
    item["path"].unlink()
    restored = svc.restore_to_local(item["book_id"])

    assert restored is not None and restored.is_file()
    text = restored.read_text(encoding="utf-8")
    # 取回的是归档包内的旧正文（广告还在，清洗是下一步的事）
    assert "群⑥⑧45⑦⑥4⑨5" in text
    with env.db.session() as s:
        row = s.get(BookFile, item["file_id"])
        loc = next((l for l in row.locations if l.kind == LocationKind.LOCAL), None)
        assert loc is not None and Path(loc.path).is_file()
        assert loc.size == restored.stat().st_size and loc.sha256
