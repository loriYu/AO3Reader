"""C-2 只读历史 / 归档查询层测试（HistoryReader，隔离库，无 Qt）。

口径：
- 仅隔离临时目录 + 隔离 SQLite；不触正式库、正式资料目录与真实云盘；
- 复用 C-1 已验收的版本留痕与归档条目记录；本测试只验证只读回读，不做恢复、
  替换、删除、覆盖或重新归档；
- 查询异常不被吞：向上传播，由展示层兜底；空 book_id 返回空，不伪造数据。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library import orm
from ncm2.library.ingest import IngestService
from ncm2.library.reader import HistoryReader


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _write(paths: Ncm2Paths, rel: str, text: str) -> Path:
    p = paths.library / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _body(tail: str = "") -> str:
    return "正文段落内容，铺陈情节与人物对话。" * 30 + tail


@pytest.fixture()
def env(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    svc = IngestService(db, guard, paths, hash_service=HashService())
    reader = HistoryReader(db)
    yield db, svc, paths, reader
    db.close()


def _change(svc: IngestService, book_id: str, paths: Ncm2Paths, tail: str, name: str) -> str:
    data = _body(tail).encode("utf-8")
    return svc.register_version_change(
        book_id, source_path=str(paths.library / name),
        sha=HashService.hash_bytes(data), size=len(data), original_name=name,
    )


def _insert_archive(db: Database, book_id: str, *, status: str, kind: str,
                    path: str, sha: str, size: int, version_no: int, note: str = "") -> None:
    with db.session() as s:
        s.add(orm.ArchiveEntryRow(
            entry_id=f"entry-{status}-{version_no}",
            book_id=book_id, file_id="", version_id="", version_no=version_no,
            archive_path=path, source_sha256=sha, archive_sha256=sha, size=size,
            kind=kind, status=status, parent_entry_id="", task_id=None,
            note=note, created_at=datetime.now(),
        ))


# ---- 1. 首次入库：版本只读回读，字段齐全 ----

def test_first_ingest_version_readback(env):
    db, svc, paths, reader = env
    _write(paths, "沈既明-北岸来信.txt", _body("甲。"))
    report = svc.import_paths([str(paths.library)])
    book_id = report.items[0].book_id
    assert book_id

    versions = reader.list_versions(book_id)
    assert len(versions) == 1
    v = versions[0]
    assert v.status == orm.VERSION_STATUS_CURRENT
    assert v.relation == orm.REL_INITIAL
    assert v.sha256 == report.items[0].sha256
    assert v.size == report.items[0].size
    assert v.source_path
    assert v.original_name == "沈既明-北岸来信.txt"
    assert v.created_at is not None
    assert v.parent_version_id == ""
    assert v.version_id

    current = reader.get_current_version(book_id)
    assert current is not None and current.version_id == v.version_id


# ---- 2. 连续两次变化：父子链、唯一 current、升序 ----

def test_version_chain_parent_links_and_single_current(env):
    db, svc, paths, reader = env
    _write(paths, "书.txt", _body("v1。"))
    book_id = svc.import_paths([str(paths.library)]).items[0].book_id

    _change(svc, book_id, paths, "v2 内容", "书.txt")
    _change(svc, book_id, paths, "v3 内容", "书.txt")

    versions = reader.list_versions(book_id)
    assert len(versions) == 3
    assert [v.relation for v in versions] == [
        orm.REL_INITIAL, orm.REL_CHANGED, orm.REL_CHANGED,
    ]
    current = [v for v in versions if v.status == orm.VERSION_STATUS_CURRENT]
    assert len(current) == 1
    assert current[0].version_id == versions[-1].version_id
    assert versions[1].parent_version_id == versions[0].version_id
    assert versions[2].parent_version_id == versions[1].version_id
    # 旧版本指纹 / 路径 / 原名 / 时间保留未被覆盖。
    assert versions[0].status == orm.VERSION_STATUS_HISTORICAL
    assert versions[0].sha256
    assert versions[0].original_name == "书.txt"


# ---- 3. 跨路径同内容：不重复制造内容实体 ----

def test_other_path_same_content_no_duplicate_version(env):
    db, svc, paths, reader = env
    content = _body("同内容")
    _write(paths, "沈既明-北岸来信.txt", content)
    book_id = svc.import_paths([str(paths.library)]).items[0].book_id

    _write(paths, "另一目录/沈既明-北岸来信.txt", content)
    svc.import_paths([str(paths.library)])

    versions = reader.list_versions(book_id)
    assert len(versions) == 1
    with db.session() as s:
        files = s.scalars(
            select(orm.BookFileRow).where(orm.BookFileRow.book_id == book_id)
        ).all()
    assert len(files) == 2


# ---- 4. uncertain：回读为待确认，不切换 current ----

def test_uncertain_readback_not_current(env):
    db, svc, paths, reader = env
    _write(paths, "书.txt", _body("正本。"))
    book_id = svc.import_paths([str(paths.library)]).items[0].book_id

    data = _body("存疑内容").encode("utf-8")
    svc.register_version_uncertain(
        book_id, source_path=str(paths.library / "书.txt"),
        sha=HashService.hash_bytes(data), size=len(data),
        original_name="书.txt", note="身份尚未确认",
    )

    versions = reader.list_versions(book_id)
    uncertain = [v for v in versions if v.relation == orm.REL_UNCERTAIN]
    assert len(uncertain) == 1
    assert uncertain[0].status != orm.VERSION_STATUS_CURRENT
    current = reader.get_current_version(book_id)
    assert current is not None
    assert current.relation != orm.REL_UNCERTAIN


# ---- 5. 归档条目只读回读：状态 / 路径 / 大小 / 时间原样透传 ----

def test_archive_entries_readback_statuses(env):
    db, svc, paths, reader = env
    _write(paths, "书.txt", _body("归档。"))
    book_id = svc.import_paths([str(paths.library)]).items[0].book_id

    _insert_archive(db, book_id, status=orm.ARCHIVE_STATUS_VERIFIED,
                    kind=orm.ARCHIVE_KIND_INITIAL, path="Archive/v1.zip",
                    sha="a" * 64, size=1200, version_no=1)
    _insert_archive(db, book_id, status=orm.ARCHIVE_STATUS_MISSING,
                    kind=orm.ARCHIVE_KIND_CHANGED, path="Archive/v2.zip",
                    sha="b" * 64, size=1300, version_no=2, note="副本已不在")
    _insert_archive(db, book_id, status=orm.ARCHIVE_STATUS_MISMATCH,
                    kind=orm.ARCHIVE_KIND_DUPLICATE, path="Archive/v3.zip",
                    sha="c" * 64, size=1400, version_no=3)

    entries = reader.list_archive_entries(book_id)
    assert len(entries) == 3
    by_status = {e.status: e for e in entries}
    assert set(by_status) == {
        orm.ARCHIVE_STATUS_VERIFIED, orm.ARCHIVE_STATUS_MISSING, orm.ARCHIVE_STATUS_MISMATCH,
    }
    missing = by_status[orm.ARCHIVE_STATUS_MISSING]
    assert missing.archive_path == "Archive/v2.zip"
    assert missing.size == 1300
    assert missing.note == "副本已不在"
    assert missing.created_at is not None
    assert by_status[orm.ARCHIVE_STATUS_VERIFIED].kind == orm.ARCHIVE_KIND_INITIAL


# ---- 6. 空 book_id：空结果，不查询 ----

def test_empty_book_id_returns_empty(env):
    _, _, _, reader = env
    assert reader.list_versions("") == []
    assert reader.get_current_version("") is None
    assert reader.list_archive_entries("") == []


# ---- 7. 查询异常向上传播，不吞成空成功 ----

def test_read_failure_propagates(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()

    class BoomSession:
        def __enter__(self):
            raise RuntimeError("模拟数据库读取失败")

        def __exit__(self, *exc):
            return False

    reader = HistoryReader(db)
    reader._db = type("D", (), {"session": lambda self: BoomSession()})()

    with pytest.raises(RuntimeError, match="模拟数据库读取失败"):
        reader.list_versions("b1")
    with pytest.raises(RuntimeError, match="模拟数据库读取失败"):
        reader.list_archive_entries("b1")
    db.close()


# ---- 8. 历史指纹回归：历史不丢，仍仅一条 current ----

def test_revert_to_history_keeps_history_single_current(env):
    db, svc, paths, reader = env
    v1_text = _body("v1 历史内容。")
    v2_text = _body("v2 中间内容。")
    _write(paths, "书.txt", v1_text)
    book_id = svc.import_paths([str(paths.library)]).items[0].book_id

    _write(paths, "书.txt", v2_text)
    svc.import_paths([str(paths.library)])

    # 正文写回 v1 历史指纹（历史回归）。
    _write(paths, "书.txt", v1_text)
    svc.import_paths([str(paths.library)])

    versions = reader.list_versions(book_id)
    assert len(versions) == 2  # 历史行复用，不新增第三条
    current = [v for v in versions if v.status == orm.VERSION_STATUS_CURRENT]
    assert len(current) == 1
    assert current[0].sha256 == HashService.hash_bytes(v1_text.encode("utf-8"))
    # 旧 v2 历史行仍在，未被删除。
    historical = [v for v in versions if v.status == orm.VERSION_STATUS_HISTORICAL]
    assert len(historical) == 1
    assert historical[0].sha256 == HashService.hash_bytes(v2_text.encode("utf-8"))
