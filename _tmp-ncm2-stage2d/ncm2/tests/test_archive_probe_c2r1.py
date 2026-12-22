"""C-2 R1：归档副本真实状态只读核验测试（隔离库，无 Qt）。

口径：
- 仅隔离临时目录 + 隔离 SQLite + 真实临时归档文件；不触正式库、正式资料与云端；
- 核验只读取回记录并检查当前文件存在性 / 大小 / 哈希 / 关联，不回写库状态，
  不调用 ``verify_book`` / ``reconcile_pending``，不重新归档、不动副本文件；
- 数据库历史记录状态与本次观察状态分开表达；记录称已核验但实际未通过时标冲突。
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
from ncm2.library.archive_probe import ArchiveProbe
from ncm2.library.ingest import IngestService
from ncm2.library.models import (
    OBS_HASH_MISMATCH,
    OBS_INACCESSIBLE,
    OBS_LINK_CONFLICT,
    OBS_LINK_MISSING,
    OBS_MISSING,
    OBS_OK,
    OBS_PATH_INVALID,
    OBS_SIZE_MISMATCH,
    OBS_VERSION_MISSING,
)
from ncm2.library.reader import HistoryReader


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _body(tail: str = "") -> str:
    return "正文段落内容，铺陈情节与人物对话。" * 30 + tail


@pytest.fixture()
def probe_env(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    svc = IngestService(db, guard, paths, hash_service=HashService())
    reader = HistoryReader(db)
    probe = ArchiveProbe(db, paths)

    (paths.library / "书.txt").write_text(_body("正本。"), encoding="utf-8")
    book_id = svc.import_paths([str(paths.library)]).items[0].book_id
    version_id = reader.list_versions(book_id)[0].version_id

    yield db, svc, paths, reader, probe, book_id, version_id
    db.close()


def _put_archive(paths: Ncm2Paths, book_id: str, version_no: int, data: bytes) -> Path:
    p = paths.archive / book_id / f"v{version_no}.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _insert_entry(db: Database, book_id: str, version_id: str, *,
                  path: str, sha: str, size: int, version_no: int,
                  kind: str = orm.ARCHIVE_KIND_INITIAL,
                  status: str = orm.ARCHIVE_STATUS_VERIFIED, note: str = "") -> str:
    entry_id = f"entry-{version_no}"
    with db.session() as s:
        s.add(orm.ArchiveEntryRow(
            entry_id=entry_id, book_id=book_id, file_id="", version_id=version_id,
            version_no=version_no, archive_path=path, source_sha256=sha,
            archive_sha256=sha, size=size, kind=kind, status=status,
            parent_entry_id="", task_id=None, note=note, created_at=datetime.now(),
        ))
    return entry_id


# ---- 1. 存在 + 大小匹配 + 哈希匹配 + 关联有效：当前检查通过 ----

def test_probe_ok_when_file_matches(probe_env):
    db, _, paths, _, probe, book_id, version_id = probe_env
    data = _body("匹配副本。").encode("utf-8")
    p = _put_archive(paths, book_id, 1, data)
    sha = HashService.hash_bytes(data)
    _insert_entry(db, book_id, version_id, path=str(p), sha=sha, size=len(data), version_no=1)

    results = probe.probe_entries(book_id)
    assert len(results) == 1
    r = results[0]
    assert r.observed == OBS_OK
    assert r.conflict is False
    assert r.recorded_status == orm.ARCHIVE_STATUS_VERIFIED
    assert r.actual_size == len(data)
    assert r.actual_sha256 == sha


# ---- 2. 文件已删除：副本缺失 ----

def test_probe_missing_when_file_deleted(probe_env):
    db, _, paths, _, probe, book_id, version_id = probe_env
    data = _body("将被删除。").encode("utf-8")
    p = _put_archive(paths, book_id, 1, data)
    sha = HashService.hash_bytes(data)
    _insert_entry(db, book_id, version_id, path=str(p), sha=sha, size=len(data), version_no=1)
    p.unlink()

    r = probe.probe_entries(book_id)[0]
    assert r.observed == OBS_MISSING
    assert r.actual_size is None and r.actual_sha256 is None
    assert r.conflict is True  # 记录称已核验，实际缺失


# ---- 3. 内容被改：哈希不一致 ----

def test_probe_hash_mismatch_when_content_changed(probe_env):
    db, _, paths, _, probe, book_id, version_id = probe_env
    recorded = _body("原始副本。").encode("utf-8")
    p = _put_archive(paths, book_id, 1, recorded)
    recorded_sha = HashService.hash_bytes(recorded)
    _insert_entry(db, book_id, version_id, path=str(p), sha=recorded_sha,
                  size=len(recorded), version_no=1)

    altered = bytearray(recorded)
    altered[10] = (altered[10] ^ 0xFF) & 0xFF  # 等长改动：大小不变，哈希改变
    p.write_bytes(bytes(altered))

    r = probe.probe_entries(book_id)[0]
    assert r.observed == OBS_HASH_MISMATCH
    assert r.actual_sha256 == HashService.hash_bytes(altered)
    assert r.conflict is True


# ---- 4. 大小被改变：大小不一致 ----

def test_probe_size_mismatch_when_size_changed(probe_env):
    db, _, paths, _, probe, book_id, version_id = probe_env
    recorded = _body("原始副本。").encode("utf-8")
    p = _put_archive(paths, book_id, 1, recorded)
    recorded_sha = HashService.hash_bytes(recorded)
    _insert_entry(db, book_id, version_id, path=str(p), sha=recorded_sha,
                  size=len(recorded) + 100, version_no=1)  # 记录大小虚高 100 字节

    r = probe.probe_entries(book_id)[0]
    assert r.observed == OBS_SIZE_MISMATCH
    assert r.actual_size == len(recorded)
    assert r.conflict is True


# ---- 5. 路径越出归档根：拒绝访问，路径异常 ----

def test_probe_path_invalid_outside_archive_root(probe_env):
    db, _, paths, _, probe, book_id, version_id = probe_env
    # 指向隔离 Library 根之外的位置；归档守卫只允许 Archive 根内。
    outside = paths.root / "outside" / "evil.txt"
    outside.parent.mkdir(parents=True, exist_ok=True)
    outside.write_bytes("x".encode("utf-8"))
    _insert_entry(db, book_id, version_id, path=str(outside),
                  sha="a" * 64, size=1, version_no=1)

    r = probe.probe_entries(book_id)[0]
    assert r.observed == OBS_PATH_INVALID
    assert r.actual_size is None and r.actual_sha256 is None


# ---- 6. 关联 book_id / version_id 不匹配：关联异常 ----

def test_probe_link_conflict_and_missing(probe_env):
    db, _, paths, _, probe, book_id, version_id = probe_env
    data = _body("关联副本。").encode("utf-8")
    p = _put_archive(paths, book_id, 1, data)
    sha = HashService.hash_bytes(data)

    # 6a: version_id 指向不存在的版本 → 版本不存在。
    _insert_entry(db, book_id, "no-such-version", path=str(p), sha=sha,
                  size=len(data), version_no=1)
    # 6b: 版本关联缺失（version_id 为空）→ 资料关联缺失。
    _insert_entry(db, book_id, "", path=str(p), sha=sha,
                  size=len(data), version_no=2)

    # 6c: 另造一本，条目挂到不存在的 ghost，但版本归属另一本书 → 归属冲突。
    (paths.library / "另一本.txt").write_text(_body("另一本。"), encoding="utf-8")
    other_svc = IngestService(
        db, PathGuard([paths.library, paths.archive, paths.temp]),
        paths, hash_service=HashService(),
    )
    other_id = other_svc.import_paths([str(paths.library)]).items[0].book_id
    other_version = HistoryReader(db).list_versions(other_id)[0].version_id
    ghost = "ffffffffffffffffffffffffffffffff"
    _insert_entry(db, ghost, other_version, path=str(p), sha=sha,
                  size=len(data), version_no=3)

    by_version = {r.entry.version_no: r for r in probe.probe_entries(book_id)}
    assert by_version[1].observed == OBS_VERSION_MISSING
    assert by_version[2].observed == OBS_LINK_MISSING

    ghost_results = probe.probe_entries(ghost)
    assert len(ghost_results) == 1
    conflict = ghost_results[0]
    assert conflict.observed == OBS_LINK_CONFLICT
    assert conflict.entry.version_id == other_version


# ---- 7. 记录 VERIFIED 但文件已删：不得显示当前检查通过，标冲突 ----

def test_probe_verified_record_but_missing_flags_conflict(probe_env):
    db, _, paths, _, probe, book_id, version_id = probe_env
    data = _body("曾经存在。").encode("utf-8")
    p = _put_archive(paths, book_id, 1, data)
    sha = HashService.hash_bytes(data)
    _insert_entry(db, book_id, version_id, path=str(p), sha=sha,
                  size=len(data), version_no=1)
    p.unlink()

    r = probe.probe_entries(book_id)[0]
    assert r.recorded_status == orm.ARCHIVE_STATUS_VERIFIED
    assert r.observed != OBS_OK
    assert r.conflict is True


# ---- 8. 文件不可访问 / 检查抛异常：不伪造通过 ----

def test_probe_inaccessible_when_hash_read_fails(probe_env, monkeypatch):
    db, _, paths, _, probe, book_id, version_id = probe_env
    data = _body("可读副本。").encode("utf-8")
    p = _put_archive(paths, book_id, 1, data)
    sha = HashService.hash_bytes(data)
    _insert_entry(db, book_id, version_id, path=str(p), sha=sha,
                  size=len(data), version_no=1)

    def _boom(_path):
        raise RuntimeError("模拟读取失败")

    monkeypatch.setattr(probe._hash, "hash_file", _boom)
    r = probe.probe_entries(book_id)[0]
    assert r.observed == OBS_INACCESSIBLE
    assert r.observed != OBS_OK


# ---- 9. 只读核验前后：数据库记录完全一致，不被改写 ----

def test_probe_is_readonly_database_unchanged(probe_env):
    db, _, paths, _, probe, book_id, version_id = probe_env
    data = _body("只读前后。").encode("utf-8")
    p = _put_archive(paths, book_id, 1, data)
    sha = HashService.hash_bytes(data)
    entry_id = _insert_entry(db, book_id, version_id, path=str(p), sha=sha,
                             size=len(data), version_no=1, note="原始备注")

    def _snapshot():
        with db.session() as s:
            row = s.get(orm.ArchiveEntryRow, entry_id)
            return (row.status, row.note, row.archive_sha256, row.size,
                    row.archive_path, row.source_sha256, row.kind, row.version_id)

    before = _snapshot()
    probe.probe_entries(book_id)
    after = _snapshot()
    assert before == after


# ---- 10. 不调用任何回写状态的归档服务方法 ----

def test_probe_does_not_invoke_writeback_service(probe_env):
    db, _, paths, _, probe, book_id, version_id = probe_env
    data = _body("无写回。").encode("utf-8")
    p = _put_archive(paths, book_id, 1, data)
    sha = HashService.hash_bytes(data)
    _insert_entry(db, book_id, version_id, path=str(p), sha=sha,
                  size=len(data), version_no=1)

    # 只读核验器自身不依赖归档编排服务，也不暴露回写 / 复核入口。
    for forbidden in ("verify_book", "reconcile_pending", "archive", "record_entry"):
        assert not hasattr(probe, forbidden)

    called = []

    class _StubService:
        def verify_book(self, _bid):
            called.append("verify_book")

        def reconcile_pending(self, _bid=None):
            called.append("reconcile_pending")

    # 即便环境里挂着写状态服务，probe 链路也不应触碰它。
    probe._writeback = _StubService()
    probe.probe_entries(book_id)
    assert called == []
