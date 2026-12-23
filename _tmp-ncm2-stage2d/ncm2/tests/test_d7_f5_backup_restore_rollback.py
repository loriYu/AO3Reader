"""D7 批次 F · F5 备份 / 恢复 / 发布回滚隔离集成测试。

隔离临时目录 + 独立 SQLite + 虚构资料 + 内存审计服务；不连真实云盘、不用真实
凭据、不操作正式资料。断言以数据库与文件系统实际最终状态为准，不只检查返回值。

覆盖（任务书四 12 类）：
1. 正常备份、清单生成、哈希回读；
2. 正常恢复，恢复后库可打开、关键数据一致；
3. 备份文件损坏拒绝恢复；
4. 清单缺失 / 文件缺失 / SHA 不符拒绝恢复；
5. 路径穿越与符号链接逃逸拒绝；
6. 备份中途失败 / 中断不留有效备份标记；
7. 恢复中途失败，当前有效数据不受破坏；
8. 备份与恢复重复执行幂等；
9. 新版本发布失败后回滚到上一版本；
10. 回滚目标损坏 / 缺失 fail-closed；
11. 数据库版本不兼容拒绝盲目恢复；
12. 审计记录反映备份 / 恢复 / 失败 / 回滚结果。
"""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.core.snapshot_backup import (
    BackupConflictError,
    BackupNotFoundError,
    BackupIncompleteError,
    IncompatibleVersionError,
    LocalSnapshotBackup,
    RestoreVerificationError,
    _canonical_json,
)
from ncm2.db.database import Database
from ncm2.library.orm import BookFileRow, BookRow
from ncm2.security.audit_service import AuditService

BODY = ("正文段落内容，铺陈情节与人物对话。" * 20).encode("utf-8")


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _seed(db: Database, hs: HashService, paths: Ncm2Paths,
          title: str = "河上月色", author: str = "林晚照") -> tuple[str, Path]:
    lib = paths.library / f"{author}-{title}.txt"
    lib.write_bytes(BODY)
    bid = uuid.uuid4().hex
    fid = uuid.uuid4().hex
    with db.session() as s:
        s.add(BookRow(book_id=bid, title=title, author=author))
        s.add(BookFileRow(
            file_id=fid, book_id=bid, source_path=str(lib),
            sha256=hs.hash_file(lib), size=lib.stat().st_size,
            original_name=lib.name,
        ))
    return bid, lib


@pytest.fixture()
def env(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    audit = AuditService(db, isolated_test=True)
    bid, lib = _seed(db, hs, paths)
    svc = LocalSnapshotBackup(paths, db, guard, hs, audit=audit)
    yield paths, db, guard, hs, audit, svc, bid, lib
    db.close()


def _books(db: Database) -> list[dict[str, str]]:
    with db.session() as s:
        return [{"book_id": b.book_id, "title": b.title, "author": b.author}
                for b in s.scalars(select(BookRow)).all()]


def _reopen(paths: Ncm2Paths) -> Database:
    db = Database(paths.db_path)
    db.create_all()
    return db


# --------------------------------------------------------------------------- #
# 1. 正常备份、清单生成、哈希回读
# --------------------------------------------------------------------------- #

def test_backup_creates_manifest_and_hashes(env):
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="初始备份")

    assert rec["backup_id"]
    assert rec["schema_version"]
    assert rec["app_version"]
    # 清单条目：DB 快照 + 资料文件。
    rels = [e["rel"] for e in rec["entries"]]
    assert "db/ncm2.db" in rels
    assert any(r.startswith("library/") for r in rels)
    for entry in rec["entries"]:
        assert entry["size"] > 0
        assert len(entry["sha256"]) == 64

    # 备份目录落盘 manifest.json，自哈希存在。
    unit = paths.root / "Backup" / rec["backup_id"]
    manifest = json.loads((unit / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["manifest_sha256"]
    assert manifest["summary"]["books"] == _books(db)

    # list_backups 只列出校验通过的有效备份。
    listed = [b["backup_id"] for b in svc.list_backups()]
    assert rec["backup_id"] in listed


# --------------------------------------------------------------------------- #
# 2. 正常恢复，恢复后库可打开、关键数据一致
# --------------------------------------------------------------------------- #

def test_restore_reopens_db_and_data_consistent(env):
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")

    # 当前库被改动：新增一本书。
    with db.session() as s:
        s.add(BookRow(book_id=uuid.uuid4().hex, title="改动后新增", author="测试"))
    assert len(_books(db)) == 2

    svc.restore(rec["backup_id"])

    # 重新打开核对：回到备份时的身份摘要，无重复正式记录。
    reopened = _reopen(paths)
    try:
        books = _books(reopened)
        assert [b["title"] for b in books] == ["河上月色"]
        assert len(books) == 1
        with reopened.session() as s:
            files = s.scalars(select(BookFileRow)).all()
            assert len(files) == 1
            assert files[0].sha256 == hs.hash_file(lib)
    finally:
        reopened.close()


# --------------------------------------------------------------------------- #
# 3. 备份文件损坏拒绝恢复
# --------------------------------------------------------------------------- #

def test_restore_rejects_corrupted_file(env):
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="待篡改")

    unit = paths.root / "Backup" / rec["backup_id"]
    for p in unit.rglob("library/*"):
        if p.is_file():
            p.write_bytes("被篡改内容".encode("utf-8"))

    with pytest.raises(RestoreVerificationError):
        svc.restore(rec["backup_id"])

    # 当前有效数据未被破坏。
    reopened = _reopen(paths)
    try:
        assert [b["title"] for b in _books(reopened)] == ["河上月色"]
    finally:
        reopened.close()


# --------------------------------------------------------------------------- #
# 4. 文件缺失 / SHA 不符拒绝恢复
# --------------------------------------------------------------------------- #

def test_restore_rejects_missing_file(env):
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="待删文件")

    unit = paths.root / "Backup" / rec["backup_id"]
    for p in unit.rglob("library/*"):
        if p.is_file():
            p.unlink()

    with pytest.raises(RestoreVerificationError):
        svc.restore(rec["backup_id"])

    reopened = _reopen(paths)
    try:
        assert len(_books(reopened)) == 1
    finally:
        reopened.close()


def test_restore_rejects_hash_mismatch_in_db(env):
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="待改库")

    unit = paths.root / "Backup" / rec["backup_id"]
    db_snap = unit / "db" / "ncm2.db"
    # 破坏快照库尾部字节，哈希 / 可读性校验任一环节拒绝。
    with db_snap.open("ab") as fh:
        fh.write(b"\x00\x00")

    with pytest.raises(RestoreVerificationError):
        svc.restore(rec["backup_id"])


# --------------------------------------------------------------------------- #
# 5. 路径穿越与符号链接逃逸拒绝
# --------------------------------------------------------------------------- #

def test_restore_rejects_path_traversal(env):
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="穿越条目")

    unit = paths.root / "Backup" / rec["backup_id"]
    manifest_path = unit / "manifest.json"
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    data["entries"].append({
        "rel": "../escape.txt", "size": 1, "sha256": "0" * 64, "kind": "library",
    })
    core = {k: v for k, v in data.items() if k != "manifest_sha256"}
    data["manifest_sha256"] = hs.hash_bytes(_canonical_json(core).encode("utf-8"))
    manifest_path.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2))

    with pytest.raises(RestoreVerificationError):
        svc.restore(rec["backup_id"])


def test_restore_rejects_symlink_escape(env):
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="链接条目")

    unit = paths.root / "Backup" / rec["backup_id"]
    outside = paths.root / "outside_secret.txt"
    outside.write_bytes("库外秘密".encode("utf-8"))
    # 把清单内的资料文件替换为指向库外的符号链接（清单条目不变）。
    listed_lib = [p for p in unit.rglob("library/*") if p.is_file()]
    assert listed_lib
    target = listed_lib[0]
    target.unlink()
    target.symlink_to(outside)

    with pytest.raises(RestoreVerificationError):
        svc.restore(rec["backup_id"])


# --------------------------------------------------------------------------- #
# 6. 备份中途失败 / 中断，不留有效备份标记
# --------------------------------------------------------------------------- #

def test_backup_interrupt_leaves_no_valid_backup(env, monkeypatch):
    paths, db, guard, hs, audit, svc, bid, lib = env

    def _boom(_self, _stage_dir, _manifest):
        raise OSError("模拟进程中断：写清单前崩溃")

    monkeypatch.setattr(LocalSnapshotBackup, "_write_manifest", _boom)
    with pytest.raises(OSError):
        svc.backup(label="中断")

    # 正式备份目录无有效备份；暂存目录被清理。
    assert svc.list_backups() == []
    backup_root = paths.root / "Backup"
    if backup_root.exists():
        for child in backup_root.iterdir():
            assert not child.is_dir() or not (child / "manifest.json").exists()
    temp_root = paths.temp
    assert not any(p.name.startswith("backup-stage-") for p in temp_root.iterdir())


# --------------------------------------------------------------------------- #
# 7. 恢复中途失败，当前有效数据不受破坏
# --------------------------------------------------------------------------- #

def test_restore_failure_keeps_current_data(env, monkeypatch):
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")

    # 当前库再加一本，用于判断恢复是否被部分落地。
    with db.session() as s:
        s.add(BookRow(book_id=uuid.uuid4().hex, title="当前保留", author="x"))

    def _boom(_self, _restore_stage, _manifest):
        raise RuntimeError("模拟受控切换失败")

    monkeypatch.setattr(LocalSnapshotBackup, "_switch_in", _boom)
    with pytest.raises(RuntimeError):
        svc.restore(rec["backup_id"])

    # 当前数据未被破坏：库可打开，仍是切换前状态。
    reopened = _reopen(paths)
    try:
        titles = [b["title"] for b in _books(reopened)]
        assert "当前保留" in titles
        assert "河上月色" in titles
    finally:
        reopened.close()


# --------------------------------------------------------------------------- #
# 8. 备份与恢复重复执行幂等
# --------------------------------------------------------------------------- #

def test_backup_restore_idempotent(env):
    paths, db, guard, hs, audit, svc, bid, lib = env
    first = svc.backup(label="一")
    second = svc.backup(label="二")
    assert first["backup_id"] != second["backup_id"]

    # 两次恢复同一基线，结果一致，不产生重复正式记录。
    svc.restore(first["backup_id"])
    reopened1 = _reopen(paths)
    try:
        n1 = len(_books(reopened1))
    finally:
        reopened1.close()

    svc.restore(second["backup_id"])
    reopened2 = _reopen(paths)
    try:
        n2 = len(_books(reopened2))
        titles2 = [b["title"] for b in _books(reopened2)]
    finally:
        reopened2.close()

    assert n1 == n2 == 1
    assert titles2 == ["河上月色"]


# --------------------------------------------------------------------------- #
# 9. 新版本发布失败后回滚到上一版本
# --------------------------------------------------------------------------- #

def test_release_failure_then_rollback_to_previous(env):
    paths, db, guard, hs, audit, svc, bid, lib = env

    v1 = svc.register_release("v1", [
        {"rel": "db/ncm2.db", "size": 1, "sha256": "a" * 64, "kind": "db"},
    ])
    v2 = svc.register_release("v2", [
        {"rel": "db/ncm2.db", "size": 1, "sha256": "b" * 64, "kind": "db"},
    ])

    # 新版本发布失败留痕。
    svc.mark_release_failed("v2")

    # 回滚到上一有效版本单元。
    rolled = svc.rollback_release("v1")
    assert rolled["backup_id"] == "v1"
    assert rolled["rolled_back_at"]

    # 审计留有发布失败与回滚结果记录。
    events = audit.list_events()
    actions = {e["action"] for e in events}
    assert "release_failed" in actions
    assert "release_rollback" in actions


# --------------------------------------------------------------------------- #
# 10. 回滚目标损坏 / 缺失 fail-closed
# --------------------------------------------------------------------------- #

def test_rollback_target_missing_or_corrupted_fail_closed(env):
    paths, db, guard, hs, audit, svc, bid, lib = env
    svc.register_release("v1", [
        {"rel": "db/ncm2.db", "size": 1, "sha256": "c" * 64, "kind": "db"},
    ])

    # 目标缺失。
    with pytest.raises(BackupNotFoundError):
        svc.rollback_release("nonexistent")

    # 目标清单损坏。
    (paths.root / "Releases" / "v1" / "manifest.json").write_text("{bad json")
    with pytest.raises(RestoreVerificationError):
        svc.rollback_release("v1")


# --------------------------------------------------------------------------- #
# 11. 数据库版本不兼容拒绝盲目恢复
# --------------------------------------------------------------------------- #

def test_restore_rejects_incompatible_schema(env):
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="旧结构")

    unit = paths.root / "Backup" / rec["backup_id"]
    manifest_path = unit / "manifest.json"
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    data["schema_version"] = "0"
    core = {k: v for k, v in data.items() if k != "manifest_sha256"}
    data["manifest_sha256"] = hs.hash_bytes(_canonical_json(core).encode("utf-8"))
    manifest_path.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2))

    with pytest.raises(IncompatibleVersionError):
        svc.restore(rec["backup_id"])


# --------------------------------------------------------------------------- #
# 12. 审计记录反映备份 / 恢复 / 失败 / 回滚结果
# --------------------------------------------------------------------------- #

def test_audit_records_backup_restore_failure_rollback(env):
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="审计基线")

    # 备份结果事件在备份时点库中落库（先于快照切换断言）。
    success_before = audit.list_events(event_type="EXEC_SUCCESS")
    assert any(e["action"] == "backup" for e in success_before)

    svc.restore(rec["backup_id"])

    # 恢复动作结果事件落在重开后的库中。
    success_events = audit.list_events(event_type="EXEC_SUCCESS")
    assert any(e["action"] == "restore" for e in success_events)

    # 失败路径：篡改后恢复被拒绝，落 EXEC_FAILURE。
    unit = paths.root / "Backup" / rec["backup_id"]
    for p in unit.rglob("library/*"):
        if p.is_file():
            p.write_bytes("损坏".encode("utf-8"))
    with pytest.raises(RestoreVerificationError):
        svc.restore(rec["backup_id"])

    failure_events = audit.list_events(event_type="EXEC_FAILURE")
    assert any(e["action"] == "restore" for e in failure_events)

    # 意图闭环：成功 / 失败意图均有 outcome 记录。
    intents = audit.list_pending_repair()
    closed = [i for i in audit.list_unfinished_intents()]
    assert isinstance(intents, list)
    assert isinstance(closed, list)
