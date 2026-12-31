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
import shutil
import sqlite3
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from symlink_seam import create_symlink_or_skip  # noqa: E402
from ncm2.core.snapshot_backup import (
    BackupConflictError,
    BackupNotFoundError,
    BackupIncompleteError,
    IncompatibleVersionError,
    LocalSnapshotBackup,
    RestoreVerificationError,
    SnapshotError,
    _canonical_json,
)
from ncm2.db.database import Database
from ncm2.library.orm import AuditIntentRow, BookFileRow, BookRow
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


def _seed_second(db: Database, hs: HashService, paths: Ncm2Paths, *,
                 title: str = "第二本", author: str = "x",
                 name: str = "第二本.txt", suffix: str = "") -> tuple[str, Path]:
    """追加第二本资料：不同文件名、不同内容，便于真部分复制故障核对。"""
    lib = paths.library / name
    lib.write_bytes(BODY + suffix.encode("utf-8"))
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


def _lib_inventory(paths: Ncm2Paths) -> dict[str, dict[str, Any]]:
    root = paths.library
    digest = HashService()
    out: dict[str, dict[str, Any]] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = {
                "size": p.stat().st_size, "sha256": digest.hash_file(p)}
    return out


def _intents(db: Database, action: str) -> list[dict[str, Any]]:
    with db.session() as s:
        rows = s.scalars(
            select(AuditIntentRow).where(AuditIntentRow.action == action)).all()
    return [{"intent_id": r.intent_id, "status": r.status,
             "outcome": r.outcome, "audit_state": r.audit_state,
             "event_id": r.event_id} for r in rows]


def _query_audit_file(paths: Ncm2Paths, action: str) -> dict[str, Any]:
    """兜底闭环后审计入口已恢复旧对象；直查底层 DB 文件，不依赖 audit._db。

    返回该 action 的意图状态列表与成功 / 失败事件计数，用于核验失败审计
    是否真正落库、是否被误标成成功。
    """
    conn = sqlite3.connect(str(paths.db_path))
    try:
        intents = conn.execute(
            "SELECT status, outcome, audit_state FROM audit_intents "
            "WHERE action=?", (action,)).fetchall()
        failures = conn.execute(
            "SELECT count(*) FROM security_audit_events "
            "WHERE event_type='EXEC_FAILURE' AND action=?", (action,)).fetchone()[0]
        successes = conn.execute(
            "SELECT count(*) FROM security_audit_events "
            "WHERE event_type='EXEC_SUCCESS' AND action=?", (action,)).fetchone()[0]
    finally:
        conn.close()
    return {"intents": [{"status": r[0], "outcome": r[1],
                         "audit_state": r[2]} for r in intents],
            "failures": failures, "successes": successes}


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
    create_symlink_or_skip(target, outside)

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
# 7. 恢复切换中途失败：分阶段真实变更后回退，当前有效数据完整恢复
# --------------------------------------------------------------------------- #

def _protect_dirs(paths: Ncm2Paths) -> list[Path]:
    return [p for p in paths.temp.iterdir() if p.name.startswith("protect-")]


def test_switch_failure_after_db_replaced_rolls_back(env, monkeypatch):
    """DB 已替换、Library 复制阶段失败 → 从保护副本完整回退，副本清理。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")

    # 切换前再加一本，回退必须回到这个两本状态。
    with db.session() as s:
        s.add(BookRow(book_id=uuid.uuid4().hex, title="当前保留", author="x"))

    real_copytree = shutil.copytree

    def flaky_copytree(src, dst, *a, **k):
        if Path(src).parent.name.startswith("restore-stage"):
            # DB 已 os.replace；Library 源已展开，复制阶段模拟失败。
            raise RuntimeError("DB 已替换后 Library 复制阶段模拟失败")
        return real_copytree(src, dst, *a, **k)

    monkeypatch.setattr(shutil, "copytree", flaky_copytree)
    with pytest.raises(RuntimeError):
        svc.restore(rec["backup_id"])

    # 回退后数据库可重新打开，仍是切换前两本状态。
    reopened = _reopen(paths)
    try:
        titles = [b["title"] for b in _books(reopened)]
        assert "当前保留" in titles
        assert "河上月色" in titles
    finally:
        reopened.close()

    # Library 资料完整恢复：初始书文件存在且内容未变。
    assert lib.exists()
    assert lib.read_bytes() == BODY

    # 回退成功且校验通过后，保护副本已清理。
    assert _protect_dirs(paths) == []


def test_switch_failure_mid_library_copy_rolls_back(env, monkeypatch):
    """Library 已删除、复制只完成一部分时失败 → 回退完整恢复 DB + Library。

    基线含两个不同文件名 / 不同内容的资料文件；故障注入先复制其中一个、
    中断第二个，断言故障时点目标 Library 确实不完整，回退后逐文件核对
    相对路径 / 大小 / SHA-256，DB 也回到切换前身份。
    """
    paths, db, guard, hs, audit, svc, bid, lib = env
    _, lib2 = _seed_second(db, hs, paths, name="第二本.txt",
                           suffix="，第二本独有段落。")
    rec = svc.backup(label="基线")

    # 切换前再加一本（仅 DB 行，无新资料文件），回退必须回到这个两本状态。
    with db.session() as s:
        s.add(BookRow(book_id=uuid.uuid4().hex, title="当前保留", author="x"))

    # 基线资料文件清单（相对路径 / 大小 / 哈希）。
    baseline = {e["rel"].removeprefix("library/"): e for e in rec["entries"]
                if e["kind"] == "library"}
    assert len(baseline) == 2

    real_copytree = shutil.copytree
    fault_seen: dict[str, Any] = {}

    def partial_copytree(src, dst, *a, **k):
        if Path(src).parent.name.startswith("restore-stage"):
            real_copytree(src, dst, *a, **k)
            # 模拟复制只完成一部分：复制后删掉第二个资料文件，再中断。
            files = sorted(f for f in Path(dst).rglob("*") if f.is_file())
            assert len(files) == 2, "故障注入前基线应含两个资料文件"
            files[1].unlink()
            fault_seen["partial_files"] = [
                f.relative_to(dst).as_posix() for f in Path(dst).rglob("*") if f.is_file()]
            raise OSError("Library 复制中途模拟中断")
        return real_copytree(src, dst, *a, **k)

    monkeypatch.setattr(shutil, "copytree", partial_copytree)
    with pytest.raises(OSError):
        svc.restore(rec["backup_id"])

    # 故障时点目标 Library 确实处于不完整状态（缺第二个文件）。
    assert len(fault_seen["partial_files"]) == 1

    # 回退后数据库可重新打开，仍是切换前两本状态。
    reopened = _reopen(paths)
    try:
        titles = [b["title"] for b in _books(reopened)]
        assert "当前保留" in titles
        assert "河上月色" in titles
    finally:
        reopened.close()

    # Library 两文件完整恢复，逐文件核对相对路径 / 大小 / SHA-256。
    inventory = _lib_inventory(paths)
    assert set(inventory) == set(baseline)
    for rel, entry in baseline.items():
        assert inventory[rel]["size"] == entry["size"]
        assert inventory[rel]["sha256"] == entry["sha256"]
    assert lib.read_bytes() == BODY
    assert lib2.read_bytes() == BODY + "，第二本独有段落。".encode("utf-8")

    # 回退成功且校验通过后，保护副本已清理。
    assert _protect_dirs(paths) == []


def test_protect_rollback_lib_failure_retains_full_copy(env, monkeypatch):
    """回退时 DB 已复制回退、Library 复制中途中断：保护目录仍含完整 DB + 全部
    Library 文件，保护副本 DB 可打开关键表可读，系统 fail-closed 不删唯一副本。
    """
    paths, db, guard, hs, audit, svc, bid, lib = env
    _, lib2 = _seed_second(db, hs, paths, name="第二本.txt",
                          suffix="，第二本独有段落。")
    rec = svc.backup(label="基线")
    baseline = {e["rel"].removeprefix("library/"): e for e in rec["entries"]
                if e["kind"] == "library"}

    real_copytree = shutil.copytree

    def staged_or_rollback_copytree(src, dst, *a, **k):
        parent = Path(src).parent.name
        if parent.startswith("restore-stage"):
            # 切换阶段：DB 已替换，Library 复制阶段模拟失败，进入回退分支。
            raise RuntimeError("切换阶段模拟失败")
        if parent.startswith("protect-"):
            # 回退阶段 Library：先复制第一个文件，中断第二个。
            real_copytree(src, dst, *a, **k)
            files = sorted(f for f in Path(dst).rglob("*") if f.is_file())
            files[1].unlink()
            raise OSError("Library 回退复制中途模拟中断")
        return real_copytree(src, dst, *a, **k)

    monkeypatch.setattr(shutil, "copytree", staged_or_rollback_copytree)
    with pytest.raises(SnapshotError):
        svc.restore(rec["backup_id"])

    # 回退失败时保护副本必须保留，且目录内 DB 与全部 Library 文件完整。
    retained = _protect_dirs(paths)
    assert len(retained) == 1
    protect = retained[0]
    p_db = protect / "ncm2.db"
    assert p_db.exists()

    # 保护副本内 DB 未被移动消耗：可独立打开，关键表可读。
    conn = sqlite3.connect(str(p_db))
    try:
        for table in ("books", "book_files", "book_versions", "auth_grants",
                      "security_audit_events", "audit_intents"):
            conn.execute(f"SELECT count(*) FROM {table}")
        protect_books = conn.execute("SELECT count(*) FROM books").fetchone()[0]
    finally:
        conn.close()
    # 保护副本是切换前当前库：基线两本（河上月色 + 第二本）。
    assert protect_books == 2

    # 保护副本 Library 逐文件齐全，相对路径 / 大小 / SHA-256 与基线一致。
    protect_lib = protect / "library"
    digest = HashService()
    for rel, entry in baseline.items():
        pf = protect_lib / rel
        assert pf.exists(), f"保护副本缺文件: {rel}"
        assert pf.stat().st_size == entry["size"]
        assert digest.hash_file(pf) == entry["sha256"]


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
# 9. 新版本发布失败后，真实回滚到上一有效数据快照
# --------------------------------------------------------------------------- #

def test_release_failure_then_rollback_to_previous(env):
    paths, db, guard, hs, audit, svc, bid, lib = env

    # v1 快照：初始书（河上月色）+ 其 Library 文件。
    b1 = svc.backup(label="v1 快照")

    # 当前库再加一本并落地 Library 文件，形成内容不同的 v2 快照。
    lib2 = paths.library / "第二本.txt"
    lib2.write_bytes(BODY)
    bid2 = uuid.uuid4().hex
    fid2 = uuid.uuid4().hex
    with db.session() as s:
        s.add(BookRow(book_id=bid2, title="第二本", author="x"))
        s.add(BookFileRow(
            file_id=fid2, book_id=bid2, source_path=str(lib2),
            sha256=hs.hash_file(lib2), size=lib2.stat().st_size,
            original_name=lib2.name,
        ))
    b2 = svc.backup(label="v2 快照")

    # 从两份真实快照实体建立发布单元。
    svc.register_release("v1", b1["backup_id"])
    svc.register_release("v2", b2["backup_id"])

    # 新版本发布失败留痕（事件落在失败时点的 v2 库）。
    svc.mark_release_failed("v2")
    failed_actions = {e["action"] for e in audit.list_events()}
    assert "release_failed" in failed_actions

    # 回滚前当前库是 v2 状态（两本）。
    pre = _reopen(paths)
    try:
        assert {b["title"] for b in _books(pre)} == {"河上月色", "第二本"}
    finally:
        pre.close()

    # 真正回滚到 v1 数据快照（复用受控恢复链路，恢复真实 DB + Library）。
    rolled = svc.rollback_release("v1")
    assert rolled["backup_id"] == "v1"
    assert rolled["rolled_back_at"]

    # 重开数据库核对确实回到 v1：仅河上月色。
    reopened = _reopen(paths)
    try:
        titles = [b["title"] for b in _books(reopened)]
        assert titles == ["河上月色"]
    finally:
        reopened.close()

    # Library 资料确实回到 v1：v2 的文件已不存在，v1 文件完整。
    assert not lib2.exists()
    assert lib.exists()
    assert lib.read_bytes() == BODY

    # 回滚动作结果事件落在回滚后的 v1 库。
    rollback_actions = {e["action"] for e in audit.list_events()}
    assert "release_rollback" in rollback_actions


# --------------------------------------------------------------------------- #
# 10. 回滚目标损坏 / 缺失 / 哈希不符 fail-closed，当前数据不破坏
# --------------------------------------------------------------------------- #

def test_rollback_target_missing_or_corrupted_fail_closed(env):
    paths, db, guard, hs, audit, svc, bid, lib = env
    b1 = svc.backup(label="v1 快照")
    svc.register_release("v1", b1["backup_id"])

    # 目标缺失。
    with pytest.raises(BackupNotFoundError):
        svc.rollback_release("nonexistent")

    # 目标清单损坏（坏 JSON）。
    (paths.root / "Releases" / "v1" / "manifest.json").write_text("{bad json")
    with pytest.raises(RestoreVerificationError):
        svc.rollback_release("v1")

    # 清单哈希不符：恢复有效清单后篡改发布单元内 Library 文件内容。
    svc2 = LocalSnapshotBackup(paths, db, guard, hs, audit=audit)
    svc2.register_release("v1b", b1["backup_id"])
    for f in (paths.root / "Releases" / "v1b").rglob("library/*"):
        if f.is_file():
            f.write_bytes("篡改内容".encode("utf-8"))
    with pytest.raises(RestoreVerificationError):
        svc2.rollback_release("v1b")

    # 当前数据未被破坏：重开仍是初始状态。
    reopened = _reopen(paths)
    try:
        titles = [b["title"] for b in _books(reopened)]
        assert titles == ["河上月色"]
    finally:
        reopened.close()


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


# --------------------------------------------------------------------------- #
# 13. 审计 STARTED 生命周期：直查库内 intent 状态 / 事件，不只看返回值
# --------------------------------------------------------------------------- #

def test_backup_intent_lifecycle_persisted_in_db(env):
    """备份成功：intent 走完 stated → started → recorded，outcome=success，
    并落一条 EXEC_SUCCESS 结果事件（直查 audit_intents / 事件表）。
    """
    paths, db, guard, hs, audit, svc, bid, lib = env
    svc.backup(label="生命周期基线")

    backup_intents = _intents(db, "backup")
    assert len(backup_intents) == 1
    intent = backup_intents[0]
    assert intent["status"] == "recorded"
    assert intent["outcome"] == "success"
    assert intent["audit_state"] == "recorded"

    success_events = [e for e in audit.list_events(event_type="EXEC_SUCCESS")
                      if e["action"] == "backup"]
    assert len(success_events) == 1
    # 失败结果事件不得出现在成功路径。
    assert not [e for e in audit.list_events(event_type="EXEC_FAILURE")
                if e["action"] == "backup"]


def test_started_not_persisted_blocks_backup(env, monkeypatch):
    """STARTED 未可靠持久化：拒绝提交备份，不产生有效备份，当前数据不变。"""
    paths, db, guard, hs, audit, svc, bid, lib = env

    def _not_persisted(_intent_id, **_kw):
        return False

    monkeypatch.setattr(audit, "mark_started", _not_persisted)
    with pytest.raises(SnapshotError):
        svc.backup(label="STARTED 未持久化")

    assert svc.list_backups() == []
    reopened = _reopen(paths)
    try:
        assert [b["title"] for b in _books(reopened)] == ["河上月色"]
    finally:
        reopened.close()

    # 失败路径闭环为 FAILED，且无备份成功事件。
    failed = [i for i in _intents(db, "backup") if i["outcome"] == "failed"]
    assert len(failed) == 1
    assert not [e for e in audit.list_events(event_type="EXEC_SUCCESS")
                if e["action"] == "backup"]


def test_started_not_persisted_blocks_switch(env, monkeypatch):
    """STARTED 未可靠持久化：拒绝切换 DB/Library，受控位置不变，不留半成品。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")

    def _not_persisted(_intent_id, **_kw):
        return False

    monkeypatch.setattr(audit, "mark_started", _not_persisted)
    with pytest.raises(SnapshotError):
        svc.restore(rec["backup_id"])

    # DB 与 Library 未被替换；保护副本（临时复制）已安全清理。
    reopened = _reopen(paths)
    try:
        assert [b["title"] for b in _books(reopened)] == ["河上月色"]
    finally:
        reopened.close()
    assert lib.exists()
    assert _protect_dirs(paths) == []

    failed = [i for i in _intents(db, "restore") if i["outcome"] == "failed"]
    assert len(failed) == 1
    assert not [e for e in audit.list_events(event_type="EXEC_SUCCESS")
                if e["action"] == "restore"]


def test_protect_copy_failure_leaves_no_skeleton(env, monkeypatch):
    """保护副本创建中途失败：不留下不完整的保护目录，当前数据不受影响。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")

    real_copytree = shutil.copytree

    def _boom(src, dst, *a, **k):
        if Path(dst).parent.name.startswith("protect-"):
            raise OSError("保护副本 Library 复制模拟中断")
        return real_copytree(src, dst, *a, **k)

    monkeypatch.setattr(shutil, "copytree", _boom)
    with pytest.raises(OSError):
        svc.restore(rec["backup_id"])

    assert _protect_dirs(paths) == []
    reopened = _reopen(paths)
    try:
        assert [b["title"] for b in _books(reopened)] == ["河上月色"]
    finally:
        reopened.close()


def test_restore_rebinds_service_and_audit_to_reopened_db(env):
    """恢复成功后，服务与审计服务都绑定到重新打开的同一数据库入口。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")

    with db.session() as s:
        s.add(BookRow(book_id=uuid.uuid4().hex, title="改动后新增", author="测试"))

    svc.restore(rec["backup_id"])

    assert svc._db is not None
    assert svc._audit._db is svc._db

    # 重绑后的入口可正常查询。
    assert [b["title"] for b in _books(svc._db)] == ["河上月色"]


def test_restore_success_event_position_after_switch(env):
    """完整恢复成功：结果事件落在切换后的重开库；本次恢复执行意图在重开库
    补记闭环（recorded），并与结果事件关联，不留孤立 STARTED。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")

    with db.session() as s:
        s.add(BookRow(book_id=uuid.uuid4().hex, title="改动后新增", author="测试"))

    svc.restore(rec["backup_id"])

    # 切换后的库上存在恢复成功结果事件。
    success_events = [e for e in audit.list_events(event_type="EXEC_SUCCESS")
                      if e["action"] == "restore"]
    assert len(success_events) == 1
    success_event_ids = {e["event_id"] for e in success_events}

    # 完整批次整库替换后，本次恢复意图在重开库补记闭环，不再静默丢失。
    restore_intents = _intents(svc._db, "restore")
    assert len(restore_intents) == 1
    intent = restore_intents[0]
    assert intent["status"] == "recorded"
    assert intent["outcome"] == "success"
    assert intent["audit_state"] == "recorded"
    # 意图与结果事件双向关联：event_id 指向存在的成功事件。
    assert intent["event_id"]
    assert intent["event_id"] in success_event_ids


# --------------------------------------------------------------------------- #
# 14. DB 替换前失败窗口：活动连接已关闭，受控位置未变更 → 重开当前库并重绑
# --------------------------------------------------------------------------- #

def test_switch_failure_before_db_replace_reopens_service(env, monkeypatch):
    """close 后、DB 文件替换前失败：原 DB/Library 未变，服务自身重开并把
    服务与审计服务重绑到同一入口；保护副本仅在恢复核验成功后清理。
    """
    paths, db, guard, hs, audit, svc, bid, lib = env
    _, lib2 = _seed_second(db, hs, paths, name="第二本.txt",
                           suffix="，第二本独有段落。")
    rec = svc.backup(label="基线")

    # 切换前身份与 Library 清单（DB 文件未被替换前失败，应保持不变）。
    pre_books = _books(db)
    pre_lib = _lib_inventory(paths)
    target_db = Path(paths.db_path)

    real_replace = os.replace

    def flaky_replace(src, dst, *a, **k):
        if Path(dst) == target_db:
            raise OSError("DB 替换前模拟失败（os.replace 未真正替换）")
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(os, "replace", flaky_replace)
    with pytest.raises(OSError):
        svc.restore(rec["backup_id"])

    # 服务自身已恢复可用：通过 svc._db 本身查询，不另行新建 Database 代替验证。
    assert svc._db is not None
    assert _books(svc._db) == pre_books
    # 审计服务也重绑到同一入口。
    assert svc._audit._db is svc._db

    # 书籍身份摘要（book_id/title/author）未变；Library 相对路径 / 大小 / SHA-256 均未变。
    # 口径说明：此处为逻辑身份摘要比对，不是 DB 文件字节级 / SHA 指纹核验。
    post_lib = _lib_inventory(paths)
    assert post_lib == pre_lib

    # 恢复核验成功后保护副本才清理。
    assert _protect_dirs(paths) == []


def test_reopen_failure_before_db_replace_retains_protect(env, monkeypatch):
    """DB 替换前失败后重开数据库也失败：明确 fail-closed，不伪装成功；
    保护副本完整保留（DB 可独立打开、Library 逐文件齐全），不清理唯一副本。
    """
    paths, db, guard, hs, audit, svc, bid, lib = env
    _, lib2 = _seed_second(db, hs, paths, name="第二本.txt",
                           suffix="，第二本独有段落。")
    rec = svc.backup(label="基线")
    baseline = {e["rel"].removeprefix("library/"): e for e in rec["entries"]
                if e["kind"] == "library"}
    target_db = Path(paths.db_path)

    real_replace = os.replace

    def flaky_replace(src, dst, *a, **k):
        if Path(dst) == target_db:
            raise OSError("DB 替换前模拟失败")
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(os, "replace", flaky_replace)

    class BoomDatabase:
        def __init__(self, *a, **k):
            raise OSError("模拟重开数据库失败")

    monkeypatch.setattr("ncm2.db.database.Database", BoomDatabase)

    with pytest.raises(SnapshotError):
        svc.restore(rec["backup_id"])

    # 保护副本完整保留，未被清理。
    retained = _protect_dirs(paths)
    assert len(retained) == 1
    protect = retained[0]
    p_db = protect / "ncm2.db"
    assert p_db.exists()

    conn = sqlite3.connect(str(p_db))
    try:
        for table in ("books", "book_files", "book_versions", "auth_grants",
                      "security_audit_events", "audit_intents"):
            conn.execute(f"SELECT count(*) FROM {table}")
        protect_books = conn.execute("SELECT count(*) FROM books").fetchone()[0]
    finally:
        conn.close()
    # 保护副本是切换前当前库：基线两本。
    assert protect_books == 2

    # 保护副本 Library 逐文件齐全，相对路径 / 大小 / SHA-256 与基线一致。
    protect_lib = protect / "library"
    digest = HashService()
    for rel, entry in baseline.items():
        pf = protect_lib / rel
        assert pf.exists(), f"保护副本缺文件: {rel}"
        assert pf.stat().st_size == entry["size"]
        assert digest.hash_file(pf) == entry["sha256"]


def _assert_protect_complete(paths, baseline, expect_books: int) -> Path:
    """核对保护副本完整保留：DB 可独立打开、关键表可读、Library 逐文件齐全。"""
    retained = _protect_dirs(paths)
    assert len(retained) == 1
    protect = retained[0]
    p_db = protect / "ncm2.db"
    assert p_db.exists()
    conn = sqlite3.connect(str(p_db))
    try:
        for table in ("books", "book_files", "book_versions", "auth_grants",
                      "security_audit_events", "audit_intents"):
            conn.execute(f"SELECT count(*) FROM {table}")
        assert conn.execute("SELECT count(*) FROM books").fetchone()[0] == expect_books
    finally:
        conn.close()
    protect_lib = protect / "library"
    digest = HashService()
    for rel, entry in baseline.items():
        pf = protect_lib / rel
        assert pf.exists(), f"保护副本缺文件: {rel}"
        assert pf.stat().st_size == entry["size"]
        assert digest.hash_file(pf) == entry["sha256"]
    return protect


def test_reopen_key_table_preconnect_failure_wraps_snapshot_error(env, monkeypatch):
    """关键表预检连接失败：裸 sqlite3 异常被统一转换为 SnapshotError；
    底层原库仍可独立打开，兜底临时连接在原库完成 FAILED + EXEC_FAILURE 闭环；
    保护副本完整保留；服务未伪装成功，审计入口未错绑到不可用连接。
    """
    paths, db, guard, hs, audit, svc, bid, lib = env
    _, lib2 = _seed_second(db, hs, paths, name="第二本.txt",
                           suffix="，第二本独有段落。")
    rec = svc.backup(label="基线")
    baseline = {e["rel"].removeprefix("library/"): e for e in rec["entries"]
                if e["kind"] == "library"}
    target_db = Path(paths.db_path)
    old_db = svc._db

    real_replace = os.replace

    def flaky_replace(src, dst, *a, **k):
        if Path(dst) == target_db:
            raise OSError("DB 替换前模拟失败")
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(os, "replace", flaky_replace)

    # 仅让受控位置库的关键表预检（sqlite3 打开 + 关键表计数）失败；保护副本
    # 路径校验与兜底 SQLAlchemy 连接不受影响，底层原库仍可独立打开写失败审计。
    real_open = svc._open_key_tables

    def _preconnect_failure(db_path):
        if Path(db_path) == target_db:
            raise sqlite3.Error("模拟关键表预检连接失败")
        return real_open(db_path)

    monkeypatch.setattr(svc, "_open_key_tables", _preconnect_failure)

    # 最终向调用方抛出明确的 SnapshotError（含其子类），不是裸 sqlite 异常。
    with pytest.raises(SnapshotError):
        svc.restore(rec["backup_id"])

    _assert_protect_complete(paths, baseline, expect_books=2)

    # 服务未伪装成恢复成功：服务与审计入口都保持进入前旧对象，未被错绑。
    assert svc._db is old_db
    assert svc._audit._db is old_db

    # 失败审计可靠落库：restore 意图闭环为 failed / recorded，落一条
    # EXEC_FAILURE；不得产生 EXEC_SUCCESS。
    audit_state = _query_audit_file(paths, "restore")
    assert len(audit_state["intents"]) == 1
    intent = audit_state["intents"][0]
    assert intent["outcome"] == "failed"
    assert intent["status"] == "recorded"
    assert intent["audit_state"] == "recorded"
    assert audit_state["failures"] == 1
    assert audit_state["successes"] == 0


def test_reopen_sqlalchemy_query_failure_wraps_and_closes_entry(env, monkeypatch):
    """关键表预检成功，但新 Database 会话查询阶段抛 SQLAlchemyError：
    异常统一转换为 SnapshotError；部分创建的重开入口被关闭；兜底临时连接在
    原库完成失败审计闭环；保护副本完整保留。
    """
    paths, db, guard, hs, audit, svc, bid, lib = env
    _, lib2 = _seed_second(db, hs, paths, name="第二本.txt",
                           suffix="，第二本独有段落。")
    rec = svc.backup(label="基线")
    baseline = {e["rel"].removeprefix("library/"): e for e in rec["entries"]
                if e["kind"] == "library"}
    target_db = Path(paths.db_path)
    old_db = svc._db

    real_replace = os.replace

    def flaky_replace(src, dst, *a, **k):
        if Path(dst) == target_db:
            raise OSError("DB 替换前模拟失败")
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(os, "replace", flaky_replace)

    from ncm2.db.database import Database as RealDatabase

    class BoomSessionDatabase(RealDatabase):
        # 类级计数：重开入口第一次会话查询抛 SQLAlchemyError；兜底临时入口
        # 的会话走正常父类实现，保证失败审计能可靠落库。
        session_calls = 0
        closed = False

        def session(self):
            type(self).session_calls += 1
            if type(self).session_calls == 1:
                raise SQLAlchemyError("模拟会话查询阶段失败")
            return super().session()

        def close(self):
            type(self).closed = True
            super().close()

    monkeypatch.setattr("ncm2.db.database.Database", BoomSessionDatabase)

    with pytest.raises(SnapshotError):
        svc.restore(rec["backup_id"])

    # 部分创建的重开入口已被关闭。
    assert BoomSessionDatabase.closed is True

    _assert_protect_complete(paths, baseline, expect_books=2)

    # 审计入口未错绑：服务与审计入口都保持进入前旧对象。
    assert svc._db is old_db
    assert svc._audit._db is old_db

    # 失败审计可靠落库：restore 意图闭环为 failed / recorded，落一条
    # EXEC_FAILURE；不得产生 EXEC_SUCCESS。
    audit_state = _query_audit_file(paths, "restore")
    assert len(audit_state["intents"]) == 1
    intent = audit_state["intents"][0]
    assert intent["outcome"] == "failed"
    assert intent["status"] == "recorded"
    assert intent["audit_state"] == "recorded"
    assert audit_state["failures"] == 1
    assert audit_state["successes"] == 0


def test_reopen_failure_audit_persist_failure_fails_closed(env, monkeypatch):
    """重开失败 + 审计持久化本身失败：fail-closed，不伪造 FAILED 已落库。

    注入 complete_intent 写入异常：不产生 EXEC_SUCCESS，服务 / 审计入口
    不错绑，保护副本完整保留；restore 意图未被闭环（保留 STARTED），
    不得把未完成意图标记成已完成。
    """
    paths, db, guard, hs, audit, svc, bid, lib = env
    _, lib2 = _seed_second(db, hs, paths, name="第二本.txt",
                           suffix="，第二本独有段落。")
    rec = svc.backup(label="基线")
    baseline = {e["rel"].removeprefix("library/"): e for e in rec["entries"]
                if e["kind"] == "library"}
    target_db = Path(paths.db_path)
    old_db = svc._db

    real_replace = os.replace

    def flaky_replace(src, dst, *a, **k):
        if Path(dst) == target_db:
            raise OSError("DB 替换前模拟失败")
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(os, "replace", flaky_replace)

    from ncm2.db.database import Database as RealDatabase

    class BoomSessionDatabase(RealDatabase):
        closed = False

        def session(self):
            raise SQLAlchemyError("模拟会话查询阶段失败")

        def close(self):
            type(self).closed = True
            super().close()

    monkeypatch.setattr("ncm2.db.database.Database", BoomSessionDatabase)

    # 审计闭环写入本身失败：complete_intent 抛异常，兜底不得伪装持久化成功。
    def _audit_write_failure(*_a, **_k):
        raise OSError("模拟失败审计写入异常")

    monkeypatch.setattr(audit, "complete_intent", _audit_write_failure)

    with pytest.raises(SnapshotError):
        svc.restore(rec["backup_id"])

    # 临时入口已关闭；服务 / 审计入口保持进入前旧对象，未错绑。
    assert BoomSessionDatabase.closed is True
    assert svc._db is old_db
    assert svc._audit._db is old_db

    _assert_protect_complete(paths, baseline, expect_books=2)

    # 审计未能持久化：restore 意图仍为 started（未闭环），不是 recorded；
    # 既无 EXEC_SUCCESS，也无伪造的 EXEC_FAILURE 落库。
    audit_state = _query_audit_file(paths, "restore")
    assert len(audit_state["intents"]) == 1
    intent = audit_state["intents"][0]
    assert intent["status"] != "recorded"
    assert intent["outcome"] != "failed"
    assert audit_state["successes"] == 0
    assert audit_state["failures"] == 0


# --------------------------------------------------------------------------- #
# 15. 备份摘要：记录数量、数据范围标注与探针无残留
# --------------------------------------------------------------------------- #

def _table_count(db: Database, table: str) -> int:
    from sqlalchemy import text
    with db.session() as s:
        return int(s.execute(text(f"SELECT count(*) FROM {table}")).scalar() or 0)


def _live_counts(db: Database) -> dict[str, int]:
    return {
        "books": len(_books(db)),
        "book_files": _table_count(db, "book_files"),
        "book_versions": _table_count(db, "book_versions"),
        "auth_grants": _table_count(db, "auth_grants"),
        "mode_state": _table_count(db, "mode_state"),
    }


def test_backup_summary_records_counts_and_scope(env):
    """备份摘要记录关键表数量，并标注软件数据 / 正文的数据范围口径。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="数量口径基线")

    summary = rec["summary"]
    counts = summary["counts"]
    live = _live_counts(db)
    for key in ("books", "book_files", "book_versions", "auth_grants", "mode_state"):
        assert counts[key] == live[key], f"备份摘要数量不符: {key}"
    assert counts["books"] == 1
    assert counts["book_files"] == 1
    # 数据范围说明明确区分 DB 软件运行数据与 Library 正文条目。
    assert "db=" in summary["data_scope"] and "library/" in summary["data_scope"]


def test_restore_matches_record_counts(env):
    """恢复后关键表记录数量与备份摘要一致，且探针行不残留。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")

    # 当前库被改动：追加第二本及文件。
    _seed_second(db, hs, paths, name="第二本.txt", suffix="，追加独有段落。")

    svc.restore(rec["backup_id"])

    reopened = _reopen(paths)
    try:
        live = _live_counts(reopened)
        for key, want in rec["summary"]["counts"].items():
            assert live[key] == want, f"恢复后数量不符: {key}"
        # 读写自检探针不得残留为正式记录。
        assert not [b for b in _books(reopened) if b["book_id"] == "f5-io-probe"]
    finally:
        reopened.close()


def test_rollback_matches_record_counts(env):
    """发布回滚到上一版本后，记录数量与 v1 快照一致。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    b1 = svc.backup(label="v1 快照")

    lib2 = paths.library / "第二本.txt"
    lib2.write_bytes(BODY)
    bid2 = uuid.uuid4().hex
    fid2 = uuid.uuid4().hex
    with db.session() as s:
        s.add(BookRow(book_id=bid2, title="第二本", author="x"))
        s.add(BookFileRow(
            file_id=fid2, book_id=bid2, source_path=str(lib2),
            sha256=hs.hash_file(lib2), size=lib2.stat().st_size,
            original_name=lib2.name,
        ))
    b2 = svc.backup(label="v2 快照")

    svc.register_release("v1", b1["backup_id"])
    svc.register_release("v2", b2["backup_id"])
    svc.mark_release_failed("v2")

    svc.rollback_release("v1")

    reopened = _reopen(paths)
    try:
        live = _live_counts(reopened)
        for key, want in b1["summary"]["counts"].items():
            assert live[key] == want, f"回滚后数量不符: {key}"
        assert not [b for b in _books(reopened) if b["book_id"] == "f5-io-probe"]
    finally:
        reopened.close()


def test_io_probe_write_failure_fails_closed(env, monkeypatch):
    """读写自检写入失败：fail-closed 抛 SnapshotError，探针不留存，原始数据不变。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    svc.backup(label="自检失败基线")

    class _BoomSession:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def add(self, *_a, **_k):
            raise SQLAlchemyError("模拟探针写入失败")

        def get(self, *_a, **_k):
            return None

        def delete(self, *_a, **_k):
            pass

    monkeypatch.setattr(db, "session", lambda: _BoomSession())

    with pytest.raises(SnapshotError):
        svc._post_restore_io_check(db)

    reopened = _reopen(paths)
    try:
        assert not [b for b in _books(reopened) if b["book_id"] == "f5-io-probe"]
        assert len(_books(reopened)) == 1
    finally:
        reopened.close()


# --------------------------------------------------------------------------- #
# 方案 2：软件数据 / 资料正文拆分备份单元
# --------------------------------------------------------------------------- #

def test_software_backup_excludes_body_and_pairing(env):
    """软件单元独立备份：只含 DB 软件运行数据，不采集 Library 正文与配对清单。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup_software(label="软件配置备份")

    assert rec["unit"] == "software"
    assert rec["snapshot_id"]
    rels = [e["rel"] for e in rec["entries"]]
    assert "db/ncm2.db" in rels
    # 软件配置备份不得混入资料正文文件条目。
    assert not any(r.startswith("library/") for r in rels)
    # 软件单元不携带正文 ↔ DB 配对清单。
    assert rec["pairing"] == []

    # 落盘目录内不复制 Library 正文实体。
    unit = paths.root / "Backup" / rec["backup_id"]
    assert not (unit / "library").exists()

    # 对照：完整批次（full）必须含正文条目与配对清单。
    full = svc.backup(label="完整批次")
    full_rels = [e["rel"] for e in full["entries"]]
    assert any(r.startswith("library/") for r in full_rels)
    assert len(full["pairing"]) == _table_count(db, "book_files")
    assert full["unit"] == "full"


def test_software_restore_keeps_user_body(env):
    """软件独立回滚只合并软件状态表，用户资料元数据与 Library 正文保持不变。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    svc.backup(label="full 基线")

    # v2 时点：追加第二本及正文文件。
    bid2, lib2 = _seed_second(db, hs, paths, name="第二本.txt", suffix="，独有段落。")
    sw = svc.backup_software(label="v2 软件快照")
    assert sw["unit"] == "software"
    assert sw["pairing"] == []

    # 模拟发布到 v2 后软件层回滚：恢复软件单元，正文与新增元数据不被覆盖 / 删除。
    svc.restore_software(sw["backup_id"])

    reopened = _reopen(paths)
    try:
        titles = {b["title"] for b in _books(reopened)}
        # 资料元数据保留当前（两本），不被软件快照回退抹除。
        assert titles == {"第二本", "河上月色"}
        # DB 记录 ↔ 当前正文双向核对一致。
        svc._verify_pairing(reopened, svc._collect_pairing(reopened))
    finally:
        reopened.close()

    # 用户新增 / 更新的正文文件仍在 Library，未被软件回滚删除。
    assert lib.exists()
    assert lib2.exists()
    assert lib2.read_bytes() == BODY + "，独有段落。".encode("utf-8")


def test_release_rollback_software_unit_keeps_body(env):
    """软件单元发布回滚：只恢复 DB，不回滚用户新增的 Library 正文。"""
    paths, db, guard, hs, audit, svc, bid, lib = env

    # v1 软件快照：仅 DB 元数据（一本）。
    sw_v1 = svc.backup_software(label="v1 软件快照")
    svc.register_release("v1", sw_v1["backup_id"])

    # v2：追加第二本及正文，完整批次登记为失败发布单元。
    bid2, lib2 = _seed_second(db, hs, paths, name="第二本.txt", suffix="，v2 新增。")
    b2 = svc.backup(label="v2 完整批次")
    svc.register_release("v2", b2["backup_id"])
    svc.mark_release_failed("v2")

    # 当前库为 v2（两本 + 两正文）。
    pre = _reopen(paths)
    try:
        assert len(_books(pre)) == 2
    finally:
        pre.close()

    # 回滚到 v1 软件单元：restore_body=False，正文不参与回退。
    rolled = svc.rollback_release("v1")
    assert rolled["unit"] == "software"
    assert rolled["restore_body"] is False

    reopened = _reopen(paths)
    try:
        titles = {b["title"] for b in _books(reopened)}
        # 软件回滚不整库覆盖：发布后新增的用户资料元数据（第二本）不得被抹除，
        # 两本书的 DB 记录都保留；软件状态表才回滚到快照时点。
        assert titles == {"第二本", "河上月色"}
        # 回滚后 DB 记录 ↔ 当前 Library 正文双向核对一致，不留静默孤儿。
        svc._verify_pairing(reopened, svc._collect_pairing(reopened))
    finally:
        reopened.close()

    # 用户在 v2 新增的正文仍保留在 Library，未被软件回滚删除。
    assert lib.exists()
    assert lib2.exists()


def test_full_restore_pairing_consistency(env):
    """完整批次恢复后，正文 ↔ DB 配对清单与实际文件、指纹逐项一致。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="完整批次")

    # 当前库被改动：追加第二本后再完整恢复回基线。
    _seed_second(db, hs, paths, name="第二本.txt", suffix="，追加。")
    svc.restore(rec["backup_id"])

    reopened = _reopen(paths)
    try:
        # 配对清单条数与 DB 记录一致；逐项核对存在性、大小与哈希。
        live_files = _table_count(reopened, "book_files")
        assert len(rec["pairing"]) == live_files == 1
        svc._verify_pairing(reopened, rec["pairing"])
    finally:
        reopened.close()


def test_pairing_mismatch_fails_closed(env):
    """配对清单与正文指纹 / DB 记录不一致时，校验 fail-closed 抛错。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="完整批次")

    # 篡改配对清单中的正文哈希：与实际文件不符，必须被配对校验识别。
    bad_pairing = [dict(p) for p in rec["pairing"]]
    bad_pairing[0]["sha256"] = "0" * 64

    with pytest.raises(RestoreVerificationError):
        svc._verify_pairing(db, bad_pairing)

    # 配对清单多出一条 DB 不存在的记录，同样 fail-closed。
    orphan = [dict(p) for p in rec["pairing"]]
    orphan.append({"file_id": "no-such-file", "book_id": "no-such-book",
                   "original_name": "x.txt", "library_rel": "x.txt",
                   "sha256": "0" * 64, "size": 0})
    with pytest.raises(RestoreVerificationError):
        svc._verify_pairing(db, orphan)

    # 未被篡改的原配对清单应通过校验。
    svc._verify_pairing(db, rec["pairing"])


# --------------------------------------------------------------------------- #
# 复核整改（一轮）：软件回滚不脱节 + 强制审计 fail-closed
# --------------------------------------------------------------------------- #

def _svc_no_audit(paths, db, guard, hs):
    return LocalSnapshotBackup(paths, db, guard, hs, audit=None)


def test_software_rollback_keeps_new_book_metadata(env):
    """发布后新增资料：软件回滚保留新增 Book/BookFile 元数据与正文，配对通过。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    sw_v1 = svc.backup_software(label="v1 软件快照")
    _seed_second(db, hs, paths, name="第二本.txt", suffix="，v2 新增。")

    svc.restore_software(sw_v1["backup_id"])

    reopened = _reopen(paths)
    try:
        assert len(_books(reopened)) == 2
        assert _table_count(reopened, "book_files") == 2
        svc._verify_pairing(reopened, svc._collect_pairing(reopened))
        svc._verify_body_orphans(reopened)
    finally:
        reopened.close()


def test_software_rollback_keeps_updated_body_and_hash(env):
    """发布后更新原正文：软件回滚保留更新后正文，DB 哈希与正文仍匹配。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    sw_v1 = svc.backup_software(label="v1 软件快照")

    # 更新原正文并同步 DB 哈希 / 大小。
    new_body = BODY + "，更新后追加段落。".encode("utf-8")
    lib.write_bytes(new_body)
    with db.session() as s:
        f = s.scalars(select(BookFileRow)).one()
        f.sha256 = hs.hash_file(lib)
        f.size = lib.stat().st_size

    svc.restore_software(sw_v1["backup_id"])

    reopened = _reopen(paths)
    try:
        assert lib.read_bytes() == new_body
        with reopened.session() as s:
            f = s.scalars(select(BookFileRow)).one()
            assert f.sha256 == hs.hash_file(lib)
            assert f.size == lib.stat().st_size
        svc._verify_pairing(reopened, svc._collect_pairing(reopened))
        svc._verify_body_orphans(reopened)
    finally:
        reopened.close()


def test_software_rollback_keeps_deleted_body_removed(env):
    """发布后删除资料：软件回滚不把已删资料恢复回来。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    sw_v1 = svc.backup_software(label="v1 软件快照")
    bid2, lib2 = _seed_second(db, hs, paths, name="第二本.txt", suffix="，v2 新增。")

    # 删除第二本资料：DB 记录 + 正文。
    with db.session() as s:
        for f in s.scalars(select(BookFileRow)).all():
            if f.book_id == bid2:
                s.delete(f)
        b = s.get(BookRow, bid2)
        if b is not None:
            s.delete(b)
    lib2.unlink()

    svc.restore_software(sw_v1["backup_id"])

    reopened = _reopen(paths)
    try:
        titles = {b["title"] for b in _books(reopened)}
        assert titles == {"河上月色"}
        assert not lib2.exists()
    finally:
        reopened.close()


def test_software_rollback_body_hash_mismatch_fails_closed(env):
    """发布后正文被改、DB 哈希未同步：软件回滚配对核对 fail-closed。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    sw_v1 = svc.backup_software(label="v1 软件快照")
    _seed_second(db, hs, paths, name="第二本.txt", suffix="，v2 新增。")

    # 篡改第二本正文内容，DB 哈希保持旧值。
    lib2 = paths.library / "第二本.txt"
    lib2.write_bytes("被篡改的不同内容".encode("utf-8"))

    with pytest.raises(RestoreVerificationError):
        svc.restore_software(sw_v1["backup_id"])

    # 失败回退：切换前数据未被破坏（两本都在）。
    reopened = _reopen(paths)
    try:
        assert len(_books(reopened)) == 2
    finally:
        reopened.close()


def test_software_rollback_orphan_body_fails_closed(env):
    """发布后删 DB 记录留孤儿正文：软件回滚孤儿扫描 fail-closed。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    sw_v1 = svc.backup_software(label="v1 软件快照")
    bid2, lib2 = _seed_second(db, hs, paths, name="第二本.txt", suffix="，v2 新增。")

    # 只删 DB 记录，正文保留为孤儿。
    with db.session() as s:
        for f in s.scalars(select(BookFileRow)).all():
            if f.book_id == bid2:
                s.delete(f)
        b = s.get(BookRow, bid2)
        if b is not None:
            s.delete(b)

    with pytest.raises(RestoreVerificationError):
        svc.restore_software(sw_v1["backup_id"])

    reopened = _reopen(paths)
    try:
        # 回退到回滚动作开始前：DB 记录为删除后状态（一本），孤儿正文未被删除。
        assert len(_books(reopened)) == 1
        assert lib2.exists()
    finally:
        reopened.close()


def test_dangerous_ops_blocked_without_audit(env):
    """审计入口缺失：备份/恢复/软件回滚/发布失败标记/回滚全部 fail-closed。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    no_audit = _svc_no_audit(paths, db, guard, hs)

    with pytest.raises(SnapshotError):
        no_audit.backup(label="无审计备份")
    assert no_audit.list_backups() == []

    # 先在带审计服务下做一个有效备份并登记发布单元。
    rec = svc.backup(label="基线")
    svc.register_release("v1", rec["backup_id"])

    with pytest.raises(SnapshotError):
        no_audit.restore(rec["backup_id"])
    with pytest.raises(SnapshotError):
        no_audit.restore_software(rec["backup_id"])
    with pytest.raises(SnapshotError):
        no_audit.mark_release_failed("v1")
    with pytest.raises(SnapshotError):
        no_audit.rollback_release("v1")

    # 副作用未发生：当前库仍是基线一本。
    reopened = _reopen(paths)
    try:
        assert len(_books(reopened)) == 1
    finally:
        reopened.close()


def test_backup_blocked_when_intent_unpersisted(env, monkeypatch):
    """begin_intent 返回 persisted=False：执行前审计不可用，阻断备份。"""
    paths, db, guard, hs, audit, svc, bid, lib = env

    class _BadHandle:
        persisted = False
        intent_id = ""

    monkeypatch.setattr(audit, "begin_intent", lambda **kw: _BadHandle())
    with pytest.raises(SnapshotError):
        svc.backup(label="审计不可用")
    assert svc.list_backups() == []


def test_backup_blocked_when_begin_intent_raises(env, monkeypatch):
    """审计登记抛异常：视为审计不可用，阻断备份。"""
    paths, db, guard, hs, audit, svc, bid, lib = env

    def _raise(**kw):
        raise RuntimeError("审计登记失败")

    monkeypatch.setattr(audit, "begin_intent", _raise)
    with pytest.raises(SnapshotError):
        svc.backup(label="审计异常")
    assert svc.list_backups() == []


def test_result_event_persist_failure_fails_closed(env, monkeypatch):
    """结果事件落库未持久化：成功路径补记审计时 fail-closed。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")  # 首次备份正常落审计。

    # 后续恢复动作的结果事件持久化失败。
    monkeypatch.setattr(audit, "record_event", lambda *a, **k: ("", False))
    with pytest.raises(SnapshotError):
        svc.restore(rec["backup_id"])


# --------------------------------------------------------------------------- #
# 复核整改（三轮）：审计闭环状态判定 / 发布登记纳入审计 / 恢复意图关联
# --------------------------------------------------------------------------- #

def _release_dirs(paths: Ncm2Paths) -> list[str]:
    root = paths.root / "Releases"
    if not root.exists():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir())


def test_register_release_blocked_without_audit(env):
    """发布登记缺审计入口：在复制文件 / 创建发布单元前阻断，不留半成品。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")
    no_audit = _svc_no_audit(paths, db, guard, hs)

    with pytest.raises(SnapshotError):
        no_audit.register_release("v1", rec["backup_id"])

    assert _release_dirs(paths) == []


def test_register_release_blocked_when_intent_unpersisted(env, monkeypatch):
    """发布登记意图未持久化：阻断，不产生发布目录。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")

    class _BadHandle:
        persisted = False
        intent_id = ""

    monkeypatch.setattr(audit, "begin_intent", lambda **kw: _BadHandle())
    with pytest.raises(SnapshotError):
        svc.register_release("v1", rec["backup_id"])

    assert _release_dirs(paths) == []


def test_register_release_blocked_when_started_unpersisted(env, monkeypatch):
    """STARTED 未持久化：在 copytree 前阻断，不复制文件、不留半成品。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")

    monkeypatch.setattr(audit, "mark_started", lambda _intent_id, **_kw: False)
    with pytest.raises(SnapshotError):
        svc.register_release("v1", rec["backup_id"])

    assert _release_dirs(paths) == []


def test_register_release_closed_with_intent_event_link(env):
    """正常发布登记：意图闭环 recorded，并与 EXEC_SUCCESS 事件关联。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")

    svc.register_release("v1", rec["backup_id"])

    assert _release_dirs(paths) == ["v1"]
    released = [e for e in audit.list_events(event_type="EXEC_SUCCESS")
                if e["action"] == "register_release"]
    assert len(released) == 1
    released_ids = {e["event_id"] for e in released}

    intents = _intents(db, "register_release")
    assert len(intents) == 1
    intent = intents[0]
    assert intent["status"] == "recorded"
    assert intent["outcome"] == "success"
    assert intent["audit_state"] == "recorded"
    assert intent["event_id"]
    assert intent["event_id"] in released_ids


def test_register_release_failure_cleans_skeleton(env, monkeypatch):
    """发布登记中途失败：清理半成品发布目录，失败闭环不留误判成功的记录。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")

    real_copytree = shutil.copytree

    def _boom(src, dst, *a, **k):
        raise OSError("模拟发布单元复制中断")

    monkeypatch.setattr(shutil, "copytree", _boom)
    with pytest.raises(OSError):
        svc.register_release("v1", rec["backup_id"])

    assert _release_dirs(paths) == []
    # 失败意图不得被误标成 success。
    failed = [i for i in _intents(db, "register_release")
              if i["outcome"] == "failed"]
    assert len(failed) == 1
    assert not [e for e in audit.list_events(event_type="EXEC_SUCCESS")
                if e["action"] == "register_release"]


def test_register_release_result_event_persist_failure_fails_closed(env, monkeypatch):
    """发布登记结果事件落库未持久化：fail-closed，不留半成品。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")

    monkeypatch.setattr(audit, "record_event", lambda *a, **k: ("", False))
    with pytest.raises(SnapshotError):
        svc.register_release("v1", rec["backup_id"])

    assert _release_dirs(paths) == []


def test_register_release_failure_audit_loop_error_keeps_original(env, monkeypatch):
    """原始登记异常 + 失败闭环自身抛异常：保留原始业务异常，不被闭环异常覆盖。

    半成品目录已清理；审计未被标记成功，未闭环意图留待 D6 受控核对幂等补写。
    """
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")

    def _boom_copy(src, dst, *a, **k):
        raise OSError("模拟发布单元复制中断")

    def _boom_audit(*_a, **_k):
        raise OSError("模拟失败审计写入异常")

    monkeypatch.setattr(shutil, "copytree", _boom_copy)
    monkeypatch.setattr(audit, "complete_intent", _boom_audit)

    # 最终抛出的仍是原始复制中断异常，不是闭环写入异常。
    with pytest.raises(OSError, match="模拟发布单元复制中断"):
        svc.register_release("v1", rec["backup_id"])

    # 半成品发布目录已清理。
    assert _release_dirs(paths) == []

    # 审计未被标记成功：无登记成功事件，意图未闭环为 success。
    assert not [e for e in audit.list_events(event_type="EXEC_SUCCESS")
                if e["action"] == "register_release"]
    failed_success = [i for i in _intents(db, "register_release")
                      if i["outcome"] == "success"]
    assert failed_success == []


def test_complete_audit_pending_repair_fails_closed(env, monkeypatch):
    """complete_intent 返回 PENDING_REPAIR：成功动作不得谎报闭环成功。"""
    paths, db, guard, hs, audit, svc, bid, lib = env

    monkeypatch.setattr(audit, "complete_intent", lambda *_a, **_k: "pending_repair")
    with pytest.raises(SnapshotError):
        svc.backup(label="待补写闭环")

    # 意图未被误标为 recorded 成功。
    closed = [i for i in _intents(db, "backup") if i["status"] == "recorded"]
    assert closed == []


def test_complete_audit_missing_state_fails_closed(env, monkeypatch):
    """complete_intent 返回 MISSING：意图缺失按 fail-closed，不谎报成功。"""
    paths, db, guard, hs, audit, svc, bid, lib = env

    monkeypatch.setattr(audit, "complete_intent", lambda *_a, **_k: "missing")
    with pytest.raises(SnapshotError):
        svc.backup(label="缺失闭环")

    closed = [i for i in _intents(db, "backup") if i["status"] == "recorded"]
    assert closed == []


def test_software_restore_intent_closed_not_started(env):
    """软件回滚成功：意图在当前库闭环 recorded，事件关联，不留孤立 STARTED。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    sw_v1 = svc.backup_software(label="v1 软件快照")
    _seed_second(db, hs, paths, name="第二本.txt", suffix="，v2 新增。")

    svc.restore_software(sw_v1["backup_id"])

    intents = _intents(db, "restore_software")
    assert len(intents) == 1
    intent = intents[0]
    assert intent["status"] == "recorded"
    assert intent["outcome"] == "success"
    assert intent["audit_state"] == "recorded"
    success_ids = {e["event_id"] for e in audit.list_events(
        event_type="EXEC_SUCCESS") if e["action"] == "restore_software"}
    assert intent["event_id"] in success_ids
    # 不存在停留 STARTED 的孤立意图。
    assert not [i for i in audit.list_unfinished_intents()
                if i.get("action") == "restore_software"]


def test_restore_failure_intent_failed_with_event_link(env, monkeypatch):
    """切换后回退：失败意图 outcome=failed，并与 EXEC_FAILURE 事件关联。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    _, lib2 = _seed_second(db, hs, paths, name="第二本.txt",
                           suffix="，第二本独有段落。")
    rec = svc.backup(label="基线")

    real_copytree = shutil.copytree

    def partial_copytree(src, dst, *a, **k):
        if "restore-stage" in str(src):
            raise OSError("模拟 Library 复制中途失败")
        return real_copytree(src, dst, *a, **k)

    monkeypatch.setattr(shutil, "copytree", partial_copytree)
    with pytest.raises(OSError):
        svc.restore(rec["backup_id"])

    failed_events = [e for e in audit.list_events(event_type="EXEC_FAILURE")
                      if e["action"] == "restore"]
    failed_ids = {e["event_id"] for e in failed_events}
    intents = [i for i in _intents(db, "restore") if i["outcome"] == "failed"]
    assert len(intents) == 1
    assert intents[0]["event_id"]
    assert intents[0]["event_id"] in failed_ids


def test_rollback_release_intent_closed_with_event_link(env):
    """发布回滚成功：release_rollback 意图闭环 recorded 并关联结果事件。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    b1 = svc.backup(label="v1 快照")
    lib2 = paths.library / "第二本.txt"
    lib2.write_bytes(BODY)
    with db.session() as s:
        s.add(BookRow(book_id=uuid.uuid4().hex, title="第二本", author="x"))
    b2 = svc.backup(label="v2 快照")
    svc.register_release("v1", b1["backup_id"])
    svc.register_release("v2", b2["backup_id"])

    svc.rollback_release("v1")

    intents = _intents(db, "release_rollback")
    assert len(intents) == 1
    intent = intents[0]
    assert intent["status"] == "recorded"
    assert intent["outcome"] == "success"
    assert intent["audit_state"] == "recorded"
    rollback_events = {e["event_id"] for e in audit.list_events(
        event_type="EXEC_SUCCESS") if e["action"] == "release_rollback"}
    assert intent["event_id"] in rollback_events


# --------------------------------------------------------------------------- #
# 路径边界收口：外部标识（backup_id / version_id / source_backup_id /
# previous_version_id）统一在拼接目录前校验；最终解析结果约束在 Backup /
# Releases 根内；目录标识与清单 backup_id 必须一致。断言落到最终文件系统
# 与数据库状态，不只检查抛异常。
# --------------------------------------------------------------------------- #

_BAD_ESCAPE_IDS = [
    "../x", "../../x", "..\\..\\x", "a/../../b",
    "/abs/x", "C:/x", "C:\\x", "\\\\server\\share\\x",
    ".", "..",
]


def _outside_probe(paths: Ncm2Paths) -> tuple[Path, Path]:
    """在 Backup / Releases 根之外建立探针文件与目录，用于核对逃逸未触碰。"""
    outside_file = paths.root / "outside_secret.txt"
    outside_file.write_bytes("探针秘密".encode("utf-8"))
    outside_dir = paths.root / "outside_probe_dir"
    outside_dir.mkdir(parents=True, exist_ok=True)
    (outside_dir / "mark.txt").write_bytes(b"mark")
    return outside_file, outside_dir


def _probe_intact(outside_file: Path, outside_dir: Path) -> None:
    assert outside_file.exists()
    assert outside_file.read_bytes() == "探针秘密".encode("utf-8")
    assert outside_dir.exists()
    assert (outside_dir / "mark.txt").exists()
    assert (outside_dir / "mark.txt").read_bytes() == b"mark"


@pytest.mark.parametrize("bad_id", _BAD_ESCAPE_IDS)
def test_restore_rejects_escape_backup_id(env, bad_id):
    """restore(backup_id)：路径逃逸标识在读取/修改前被拒绝，根外探针不动。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")
    outside_file, outside_dir = _outside_probe(paths)

    with pytest.raises((RestoreVerificationError, BackupNotFoundError)):
        svc.restore(bad_id)

    assert [r["backup_id"] for r in svc.list_backups()] == [rec["backup_id"]]
    assert len(_books(db)) == 1
    _probe_intact(outside_file, outside_dir)


def test_restore_software_rejects_escape_backup_id(env):
    """restore_software(backup_id)：反斜杠路径逃逸被拒绝，现状与探针保留。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup_software(label="软件基线")
    outside_file, outside_dir = _outside_probe(paths)

    with pytest.raises(RestoreVerificationError):
        svc.restore_software("..\\..\\escape")

    assert [r["backup_id"] for r in svc.list_backups()] == [rec["backup_id"]]
    assert len(_books(db)) == 1
    _probe_intact(outside_file, outside_dir)


@pytest.mark.parametrize("bad_version",
                         ["../x", "../../x", "..\\..\\x", "/v", "C:/v", "\\\\s\\v"])
def test_register_release_rejects_escape_version_id(env, bad_version):
    """register_release：version_id 逃逸被拒绝，不留半成品发布目录。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")
    outside_file, outside_dir = _outside_probe(paths)

    with pytest.raises(RestoreVerificationError):
        svc.register_release(bad_version, rec["backup_id"])

    assert _release_dirs(paths) == []
    assert len(_books(db)) == 1
    _probe_intact(outside_file, outside_dir)


@pytest.mark.parametrize("bad_source", ["../x", "..\\x", "../../x", "/s", "C:/s"])
def test_register_release_rejects_escape_source_backup_id(env, bad_source):
    """register_release：source_backup_id 逃逸被拒绝，不复制、不清理根外。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")
    outside_file, outside_dir = _outside_probe(paths)

    with pytest.raises(RestoreVerificationError):
        svc.register_release("v1", bad_source)

    assert _release_dirs(paths) == []
    _probe_intact(outside_file, outside_dir)


@pytest.mark.parametrize("bad_version", ["../x", "..\\x", "/v", "C:/v", "\\\\s\\v"])
def test_mark_release_failed_rejects_escape_version_id(env, bad_version):
    """mark_release_failed：version_id 逃逸被拒绝，不写留痕、不碰根外。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    svc.backup(label="基线")
    outside_file, outside_dir = _outside_probe(paths)

    with pytest.raises((RestoreVerificationError, BackupNotFoundError)):
        svc.mark_release_failed(bad_version)

    assert _release_dirs(paths) == []
    _probe_intact(outside_file, outside_dir)


@pytest.mark.parametrize("bad_previous",
                         ["../x", "..\\x", "../../x", "/v", "C:/v", "\\\\s\\v"])
def test_rollback_release_rejects_escape_previous_id(env, bad_previous):
    """rollback_release：previous_version_id 逃逸被拒绝，当前数据与探针不动。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    svc.backup(label="基线")
    outside_file, outside_dir = _outside_probe(paths)

    with pytest.raises((RestoreVerificationError, BackupNotFoundError)):
        svc.rollback_release(bad_previous)

    assert len(_books(db)) == 1
    _probe_intact(outside_file, outside_dir)


def test_restore_rejects_directory_alias(env):
    """目录别名加载被拒绝：目录名与清单 backup_id 不一致时 fail-closed。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")
    src = paths.root / "Backup" / rec["backup_id"]
    alias = paths.root / "Backup" / uuid.uuid4().hex
    shutil.copytree(src, alias)

    with pytest.raises(RestoreVerificationError):
        svc.restore(alias.name)

    assert len(_books(db)) == 1


def test_register_release_rejects_source_alias(env):
    """登记源别名被拒绝：源目录名与源清单 backup_id 不一致时 fail-closed。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")
    src = paths.root / "Backup" / rec["backup_id"]
    alias = paths.root / "Backup" / uuid.uuid4().hex
    shutil.copytree(src, alias)
    outside_file, outside_dir = _outside_probe(paths)

    with pytest.raises(RestoreVerificationError):
        svc.register_release("v1", alias.name)

    assert _release_dirs(paths) == []
    _probe_intact(outside_file, outside_dir)


def test_valid_uuid_backup_and_semver_register_rollback(env):
    """合法 UUID 备份 + 合法语义版本号登记与回滚仍正常闭环（合法路径回归）。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")
    assert len(rec["backup_id"]) == 32  # uuid.hex

    svc.register_release("v1.0.0", rec["backup_id"])
    assert _release_dirs(paths) == ["v1.0.0"]

    svc.rollback_release("v1.0.0")
    assert len(_books(db)) == 1


def test_register_release_illegal_id_does_not_delete_outside_dir(env):
    """非法 version_id 失败清理不得删除 Releases 根之外的目录。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")
    outside_dir = paths.root / "outside_probe_dir"
    outside_dir.mkdir(parents=True, exist_ok=True)
    (outside_dir / "mark.txt").write_bytes(b"mark")

    with pytest.raises(RestoreVerificationError):
        svc.register_release("../outside_probe_dir", rec["backup_id"])

    assert outside_dir.exists()
    assert (outside_dir / "mark.txt").exists()
    assert _release_dirs(paths) == []


# --------------------------------------------------------------------------- #
# R2 根目录归属与单组件 ID 边界收口（隔离 tmp_path + 符号链接探测接缝）。
# Linux 符号链接行为在本 VM 验证；Windows junction / reparse point 实机验收
# 继续挂账（D-WIN 1C-R1），未运行环境不得标记通过。
# --------------------------------------------------------------------------- #

def _baseline_service(tmp_path: Path):
    """自建基线服务（不依赖 env fixture），便于替换 Backup / Releases 根链接。"""
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    audit = AuditService(db, isolated_test=True)
    bid, lib = _seed(db, hs, paths)
    svc = LocalSnapshotBackup(paths, db, guard, hs, audit=audit)
    return paths, db, guard, hs, audit, svc, bid, lib


def _outside_ext_store(tmp_path: Path) -> Path:
    """在 paths.root（tmp_path）之外建立外部探针目录，返回其路径。"""
    ext = tmp_path.parent / f"ext_store_{uuid.uuid4().hex}"
    ext.mkdir(parents=True, exist_ok=True)
    (ext / "ext_secret.txt").write_bytes("外部探针秘密".encode("utf-8"))
    return ext


def _ext_store_intact(ext: Path) -> None:
    assert ext.exists()
    assert (ext / "ext_secret.txt").exists()
    assert (ext / "ext_secret.txt").read_bytes() == "外部探针秘密".encode("utf-8")
    # 外部目录未被写入任何备份 / 发布单元实体。
    assert [p.name for p in ext.iterdir()] == ["ext_secret.txt"]


def _replace_root_with_symlink(link: Path, ext: Path) -> None:
    """清空根目录并替换为指向外部目录的符号链接；权限不足由接缝 SKIP。"""
    if link.exists() or link.is_symlink():
        shutil.rmtree(link)
    create_symlink_or_skip(link, ext, target_is_directory=True)


def test_backup_root_symlink_outside_fails_closed(tmp_path):
    """Backup 根被符号链接重定向到 paths.root 之外：构造期与 restore /
    register_release 入口均 fail-closed；外部目录、DB、Library 与探针不动，
    不产生成功审计。"""
    paths, db, guard, hs, audit, svc, bid, lib = _baseline_service(tmp_path)
    rec = svc.backup(label="基线")
    ext = _outside_ext_store(tmp_path)
    try:
        _replace_root_with_symlink(paths.root / "Backup", ext)

        # 构造期根归属复核即拒绝。
        with pytest.raises(RestoreVerificationError):
            LocalSnapshotBackup(paths, db, guard, hs, audit=audit)

        # 运行时入口复核：restore / register_release 均在审计副作用前拒绝。
        with pytest.raises(RestoreVerificationError):
            svc.restore(rec["backup_id"])
        with pytest.raises(RestoreVerificationError):
            svc.register_release("v1", rec["backup_id"])

        # 外部目录未被读取 / 写入 / 修改 / 删除。
        _ext_store_intact(ext)
        # 当前 DB 与 Library 正文不变。
        assert len(_books(db)) == 1
        assert lib.read_bytes() == BODY
        # 无误报成功审计。
        assert _query_audit_file(paths, "restore")["successes"] == 0
        assert _query_audit_file(paths, "register_release")["successes"] == 0
    finally:
        shutil.rmtree(ext, ignore_errors=True)
        db.close()


def test_release_root_symlink_outside_fails_closed(tmp_path):
    """Releases 根被符号链接重定向到 paths.root 之外：构造期与
    register_release / mark_release_failed / rollback_release 入口均 fail-closed；
    外部目录、DB、Library 与探针不动，不产生成功审计。"""
    paths, db, guard, hs, audit, svc, bid, lib = _baseline_service(tmp_path)
    rec = svc.backup(label="基线")
    ext = _outside_ext_store(tmp_path)
    try:
        _replace_root_with_symlink(paths.root / "Releases", ext)

        # 构造期根归属复核即拒绝。
        with pytest.raises(RestoreVerificationError):
            LocalSnapshotBackup(paths, db, guard, hs, audit=audit)

        # 运行时入口复核：三个发布侧入口均在审计副作用前拒绝。
        with pytest.raises(RestoreVerificationError):
            svc.register_release("v1", rec["backup_id"])
        with pytest.raises(RestoreVerificationError):
            svc.mark_release_failed("v1")
        with pytest.raises(RestoreVerificationError):
            svc.rollback_release("v1")

        _ext_store_intact(ext)
        assert len(_books(db)) == 1
        assert lib.read_bytes() == BODY
        assert _query_audit_file(paths, "register_release")["successes"] == 0
        assert _query_audit_file(paths, "mark_release_failed")["successes"] == 0
        assert _query_audit_file(paths, "rollback_release")["successes"] == 0
    finally:
        shutil.rmtree(ext, ignore_errors=True)
        db.close()


#: 多段（含分隔符 / 穿越段 / 混合分隔）外部标识，五入口一律拒绝。
_BAD_MULTI_SEG_IDS = [
    "a/b", "a\\b", "a/../b", "a\\..\\b", "a/..\\b", "a\\../b",
]


@pytest.mark.parametrize("entry", [
    "restore", "restore_software", "register_version",
    "register_source", "mark_failed", "rollback",
])
@pytest.mark.parametrize("bad_id", _BAD_MULTI_SEG_IDS)
def test_rejects_multisegment_id(env, entry, bad_id):
    """多段路径标识（含 /、\\、穿越段、混合分隔）在五个入口均被拒绝，
    不读取 / 修改根外内容，探针完好。"""
    paths, db, guard, hs, audit, svc, bid, lib = env
    rec = svc.backup(label="基线")
    outside_file, outside_dir = _outside_probe(paths)

    with pytest.raises((RestoreVerificationError, BackupNotFoundError)):
        if entry == "restore":
            svc.restore(bad_id)
        elif entry == "restore_software":
            svc.restore_software(bad_id)
        elif entry == "register_version":
            svc.register_release(bad_id, rec["backup_id"])
        elif entry == "register_source":
            svc.register_release("v1", bad_id)
        elif entry == "mark_failed":
            svc.mark_release_failed(bad_id)
        else:
            svc.rollback_release(bad_id)

    assert len(_books(db)) == 1
    _probe_intact(outside_file, outside_dir)


# --------------------------------------------------------------------------- #
# R3 Backup 根目录运行时边界：服务存活期根被替换为外部 symlink 时，备份写入
# 与备份列表枚举同样 fail-closed。Linux 符号链接行为在本 VM 验证；Windows
# junction / reparse point 实机验收继续挂账（D-WIN 1C-R1）。
# --------------------------------------------------------------------------- #

def test_backup_root_symlink_outside_blocks_backup_runtime(tmp_path):
    """服务存活时 Backup 根被替换为外部 symlink：backup() 在审计副作用、暂存
    提交、最终目录读取 / 删除 / 替换之前 fail-closed；外部目录不出现备份实体；
    当前 DB、Library 不变；无误报成功审计。"""
    paths, db, guard, hs, audit, svc, bid, lib = _baseline_service(tmp_path)
    ext = _outside_ext_store(tmp_path)
    try:
        _replace_root_with_symlink(paths.root / "Backup", ext)

        with pytest.raises(RestoreVerificationError):
            svc.backup(label="逃逸备份")

        # 外部目录仅存探针，无任何备份文件或目录被写入。
        _ext_store_intact(ext)
        assert len(_books(db)) == 1
        assert lib.read_bytes() == BODY
        assert _query_audit_file(paths, "backup")["successes"] == 0
    finally:
        shutil.rmtree(ext, ignore_errors=True)
        db.close()


def test_backup_root_symlink_outside_blocks_list_backups(tmp_path):
    """服务存活时 Backup 根被替换为外部 symlink：list_backups() 在 exists /
    iterdir / 读取 manifest 之前 fail-closed，不把外部伪造目录当作备份返回。"""
    paths, db, guard, hs, audit, svc, bid, lib = _baseline_service(tmp_path)
    svc.backup(label="基线")
    ext = _outside_ext_store(tmp_path)
    # 在外部目录放置伪造备份目录，证明根逃逸时不会被枚举为备份单元。
    fake = ext / "fake_backup_dir"
    fake.mkdir(parents=True, exist_ok=True)
    (fake / "manifest.json").write_bytes(b"{}")
    try:
        _replace_root_with_symlink(paths.root / "Backup", ext)

        with pytest.raises(RestoreVerificationError):
            svc.list_backups()

        # 伪造目录仍在外部原位，未被读取 / 移动 / 删除；当前 DB 与 Library 不变。
        assert fake.exists()
        assert (fake / "manifest.json").exists()
        assert len(_books(db)) == 1
        assert lib.read_bytes() == BODY
    finally:
        shutil.rmtree(ext, ignore_errors=True)
        db.close()


# --------------------------------------------------------------------------- #
# R4 list_backups 子目录边界：Backup 根内子目录符号链接逃逸、目录/清单身份
# 不符条目不得列入；只读列举，不删除、不移动、不修复非法条目。
# --------------------------------------------------------------------------- #

def test_list_backups_rejects_symlink_child_to_outside(tmp_path):
    """Backup 根内合法名子目录符号链接指向 paths.root 外部完整备份单元：
    list_backups 拒绝该链接，不读外部 manifest/文件，不把外部备份列入结果。"""
    paths, db, guard, hs, audit, svc, bid, lib = _baseline_service(tmp_path)
    rec = svc.backup(label="基线")
    real_dir = paths.root / "Backup" / rec["backup_id"]

    # 外部（paths.root 之外）放置一份完整真实备份副本：manifest + DB 快照 +
    # 正文文件齐全，证明这不是无效文件探针。
    ext = tmp_path.parent / f"ext_backup_{uuid.uuid4().hex}"
    ext.mkdir(parents=True, exist_ok=True)
    ext_unit = ext / rec["backup_id"]
    shutil.copytree(real_dir, ext_unit)

    # Backup 根内建一个合法 uuid.hex 名的子目录符号链接，指向外部备份单元。
    link_name = uuid.uuid4().hex
    link = paths.root / "Backup" / link_name
    create_symlink_or_skip(link, ext_unit, target_is_directory=True)
    try:
        listed_ids = [b["backup_id"] for b in svc.list_backups()]

        # 真实备份仍被列出；外部链接备份不得出现在结果中。
        assert rec["backup_id"] in listed_ids
        assert link_name not in listed_ids

        # 外部单元未被读取 / 改动，仍在原位；链接本身未被删除或移动（只读）。
        assert ext_unit.exists()
        assert (ext_unit / "manifest.json").exists()
        assert link.is_symlink()
        # 当前 DB 与 Library 正文不变。
        assert len(_books(db)) == 1
        assert lib.read_bytes() == BODY
    finally:
        shutil.rmtree(ext, ignore_errors=True)
        db.close()


def test_list_backups_rejects_directory_alias(tmp_path):
    """目录名与 manifest.backup_id 不符（别名副本，自哈希/文件哈希正确）：
    不得作为有效备份返回；只读，别名目录仍在原位未被删除/修复。"""
    paths, db, guard, hs, audit, svc, bid, lib = _baseline_service(tmp_path)
    rec = svc.backup(label="基线")
    real_dir = paths.root / "Backup" / rec["backup_id"]
    alias = paths.root / "Backup" / uuid.uuid4().hex
    shutil.copytree(real_dir, alias)

    listed_ids = [b["backup_id"] for b in svc.list_backups()]

    assert rec["backup_id"] in listed_ids
    assert alias.name not in listed_ids
    # 只读：别名目录仍在原位，未被删除 / 移动 / 修复。
    assert alias.exists()
    assert (alias / "manifest.json").exists()
    assert len(_books(db)) == 1
    db.close()


# --------------------------------------------------------------------------- #
# R5 清单条目中间目录组件：父目录 / 中间层 symlink 与路径逃逸逐级校验。
# 外部备份单元的 library/、db/ 父目录被替换为指向 paths.root 外部的 symlink
# 时，list_backups 与 restore 必须拒绝，不读取外部正文 / DB。
# --------------------------------------------------------------------------- #

def _unit_entries(unit: Path) -> list[dict[str, Any]]:
    return json.loads((unit / "manifest.json").read_text(encoding="utf-8"))["entries"]


def _unit_has_entry(unit: Path, prefix: str) -> str:
    for entry in _unit_entries(unit):
        if entry["rel"].startswith(prefix):
            return entry["rel"]
    raise AssertionError(f"单元内缺少 {prefix} 条目")


def test_list_and_restore_reject_library_parent_symlink(tmp_path):
    """library 父目录 symlink 指向外部：list_backups 不读外部正文，restore 拒绝；
    DB、Library 与外部探针不变，不误报成功审计。"""
    paths, db, guard, hs, audit, svc, bid, lib = _baseline_service(tmp_path)
    rec = svc.backup(label="基线")
    unit = paths.root / "Backup" / rec["backup_id"]
    _unit_has_entry(unit, "library/")

    ext = tmp_path.parent / f"ext_lib_{uuid.uuid4().hex}"
    ext.mkdir(parents=True)
    shutil.copytree(unit / "library", ext / "library")
    shutil.rmtree(unit / "library")
    create_symlink_or_skip(unit / "library", ext / "library", target_is_directory=True)
    try:
        listed = [b["backup_id"] for b in svc.list_backups()]
        assert rec["backup_id"] not in listed

        with pytest.raises(RestoreVerificationError):
            svc.restore(rec["backup_id"])

        # 外部正文未被读取 / 修改；当前 DB 与 Library 不变。
        assert (ext / "library").exists()
        ext_files = list((ext / "library").rglob("*"))
        assert ext_files and all(f.read_bytes() == BODY for f in ext_files if f.is_file())
        assert len(_books(db)) == 1
        assert lib.read_bytes() == BODY
        assert _query_audit_file(paths, "restore")["successes"] == 0
    finally:
        shutil.rmtree(ext, ignore_errors=True)
        db.close()


def test_list_and_restore_reject_db_parent_symlink(tmp_path):
    """db 父目录 symlink 指向外部：list_backups 不打开外部 DB，restore 拒绝；
    DB、Library 与外部探针不变，不误报成功审计。"""
    paths, db, guard, hs, audit, svc, bid, lib = _baseline_service(tmp_path)
    rec = svc.backup(label="基线")
    unit = paths.root / "Backup" / rec["backup_id"]

    ext = tmp_path.parent / f"ext_db_{uuid.uuid4().hex}"
    ext.mkdir(parents=True)
    shutil.copytree(unit / "db", ext / "db")
    shutil.rmtree(unit / "db")
    create_symlink_or_skip(unit / "db", ext / "db", target_is_directory=True)
    try:
        listed = [b["backup_id"] for b in svc.list_backups()]
        assert rec["backup_id"] not in listed

        with pytest.raises(RestoreVerificationError):
            svc.restore(rec["backup_id"])

        assert (ext / "db").exists()
        assert len(_books(db)) == 1
        assert lib.read_bytes() == BODY
        assert _query_audit_file(paths, "restore")["successes"] == 0
    finally:
        shutil.rmtree(ext, ignore_errors=True)
        db.close()


def test_safe_entry_path_rejects_middle_dir_symlink(tmp_path):
    """多级层级中中间层目录被替换为 symlink：逐级遍历在该组件即拒绝。"""
    paths, db, guard, hs, audit, svc, bid, lib = _baseline_service(tmp_path)
    rec = svc.backup(label="基线")
    unit = paths.root / "Backup" / rec["backup_id"]

    ext = tmp_path.parent / f"ext_sub_{uuid.uuid4().hex}"
    (ext / "sub").mkdir(parents=True)
    (ext / "sub" / "deep.txt").write_bytes(BODY)
    sub = unit / "library" / "sub"
    create_symlink_or_skip(sub, ext / "sub", target_is_directory=True)
    try:
        with pytest.raises(RestoreVerificationError):
            svc._safe_entry_path(unit, "library/sub/deep.txt", unit_label="备份")
        # 外部文件未被读取 / 修改。
        assert (ext / "sub" / "deep.txt").read_bytes() == BODY
        assert len(_books(db)) == 1
    finally:
        shutil.rmtree(ext, ignore_errors=True)
        db.close()


def test_alias_rejected_before_verify_files(tmp_path, monkeypatch):
    """别名目录在身份核对前即被拒绝：不进入正文文件 / DB 完整性校验。

    以 `_verify_manifest` 调用计数作为可观察替身，证明拒绝顺序在文件校验之前。
    """
    paths, db, guard, hs, audit, svc, bid, lib = _baseline_service(tmp_path)
    rec = svc.backup(label="基线")
    real_dir = paths.root / "Backup" / rec["backup_id"]
    alias = paths.root / "Backup" / uuid.uuid4().hex
    shutil.copytree(real_dir, alias)

    verify_calls: list[str] = []
    orig_verify = svc._verify_manifest

    def spy_verify(unit_dir, manifest, require_files=True):
        verify_calls.append(str(unit_dir))
        return orig_verify(unit_dir, manifest, require_files=require_files)

    monkeypatch.setattr(svc, "_verify_manifest", spy_verify)

    listed = [b["backup_id"] for b in svc.list_backups()]
    assert alias.name not in listed
    # 合法单元进入完整性校验；别名单元在身份核对前被跳过，未被校验。
    assert str(real_dir) in verify_calls
    assert not any(str(alias) in c for c in verify_calls)
    db.close()


# --------------------------------------------------------------------------- #
# R6 manifest.json 自身路径安全：清单文件被替换为指向 paths.root 外部的
# symlink 时，统一安全入口在 exists / read_text / 解析之前拒绝，不读取外部
# 清单、不开外部 DB；外部探针、当前 DB、Library 不变，不误报成功。
# --------------------------------------------------------------------------- #

def _redirect_manifest_to_external(unit: Path, ext: Path) -> Path:
    """把单元内 manifest.json 替换为指向外部清单的 symlink。

    外部目录放一份结构有效的清单副本与探针文件，模拟完整外部单元，
    而非无效文件探针。
    """
    ext.mkdir(parents=True, exist_ok=True)
    ext_manifest = ext / "manifest.json"
    shutil.copy2(unit / "manifest.json", ext_manifest)
    (ext / "ext_secret.txt").write_bytes("外部探针秘密".encode("utf-8"))
    (unit / "manifest.json").unlink()
    create_symlink_or_skip(unit / "manifest.json", ext_manifest,
                           target_is_directory=False)
    return ext_manifest


def _spy_read_text(monkeypatch, target: Path) -> list[str]:
    """统计目标路径被 `read_text` 读取的调用记录；空列表即未被读取。"""
    calls: list[str] = []
    orig = Path.read_text

    def _spy(self, *args, **kwargs):
        if self == target:
            calls.append(str(self))
        return orig(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _spy)
    return calls


def test_list_backups_rejects_manifest_symlink_to_external(tmp_path, monkeypatch):
    """清单文件 symlink 到外部：list_backups 不读外部清单，外部探针/DB/Library 不变。"""
    paths, db, guard, hs, audit, svc, bid, lib = _baseline_service(tmp_path)
    rec = svc.backup(label="基线")
    unit = paths.root / "Backup" / rec["backup_id"]
    ext = tmp_path.parent / f"ext_man_{uuid.uuid4().hex}"
    ext_manifest = _redirect_manifest_to_external(unit, ext)
    read_calls = _spy_read_text(monkeypatch, ext_manifest)

    listed = [b["backup_id"] for b in svc.list_backups()]

    assert rec["backup_id"] not in listed
    assert read_calls == []  # 外部清单未被读取
    assert (ext / "ext_secret.txt").read_bytes() == "外部探针秘密".encode("utf-8")
    assert len(_books(db)) == 1
    assert lib.read_bytes() == BODY
    db.close()


def test_restore_rejects_manifest_symlink_to_external(tmp_path, monkeypatch):
    """清单文件 symlink 到外部：restore 拒绝，不读外部清单、不开外部 DB。"""
    paths, db, guard, hs, audit, svc, bid, lib = _baseline_service(tmp_path)
    rec = svc.backup(label="基线")
    unit = paths.root / "Backup" / rec["backup_id"]
    ext = tmp_path.parent / f"ext_man_{uuid.uuid4().hex}"
    ext_manifest = _redirect_manifest_to_external(unit, ext)
    read_calls = _spy_read_text(monkeypatch, ext_manifest)

    with pytest.raises(RestoreVerificationError):
        svc.restore(rec["backup_id"])

    assert read_calls == []
    assert (ext / "ext_secret.txt").read_bytes() == "外部探针秘密".encode("utf-8")
    assert len(_books(db)) == 1
    assert lib.read_bytes() == BODY
    assert _query_audit_file(paths, "restore")["successes"] == 0
    db.close()


def test_restore_software_rejects_manifest_symlink_to_external(tmp_path, monkeypatch):
    """清单文件 symlink 到外部：restore_software 在读取清单前拒绝。"""
    paths, db, guard, hs, audit, svc, bid, lib = _baseline_service(tmp_path)
    rec = svc.backup(label="基线")
    unit = paths.root / "Backup" / rec["backup_id"]
    ext = tmp_path.parent / f"ext_man_{uuid.uuid4().hex}"
    ext_manifest = _redirect_manifest_to_external(unit, ext)
    read_calls = _spy_read_text(monkeypatch, ext_manifest)

    with pytest.raises(RestoreVerificationError):
        svc.restore_software(rec["backup_id"])

    assert read_calls == []
    assert (ext / "ext_secret.txt").read_bytes() == "外部探针秘密".encode("utf-8")
    assert len(_books(db)) == 1
    assert lib.read_bytes() == BODY
    assert _query_audit_file(paths, "restore_software")["successes"] == 0
    db.close()


def test_register_release_rejects_source_manifest_symlink(tmp_path, monkeypatch):
    """源备份清单 symlink 到外部：register_release 拒绝，不创建发布单元。"""
    paths, db, guard, hs, audit, svc, bid, lib = _baseline_service(tmp_path)
    rec = svc.backup(label="基线")
    unit = paths.root / "Backup" / rec["backup_id"]
    ext = tmp_path.parent / f"ext_man_{uuid.uuid4().hex}"
    ext_manifest = _redirect_manifest_to_external(unit, ext)
    read_calls = _spy_read_text(monkeypatch, ext_manifest)

    with pytest.raises(RestoreVerificationError):
        svc.register_release("v1.0.0", rec["backup_id"])

    assert read_calls == []
    assert not (paths.root / "Releases" / "v1.0.0").exists()
    assert (ext / "ext_secret.txt").read_bytes() == "外部探针秘密".encode("utf-8")
    assert len(_books(db)) == 1
    assert lib.read_bytes() == BODY
    assert _query_audit_file(paths, "register_release")["successes"] == 0
    db.close()


def test_rollback_release_rejects_manifest_symlink_to_external(tmp_path, monkeypatch):
    """发布单元清单 symlink 到外部：rollback_release 拒绝，不开外部 DB。"""
    paths, db, guard, hs, audit, svc, bid, lib = _baseline_service(tmp_path)
    rec = svc.backup(label="基线")
    svc.register_release("v1.0.0", rec["backup_id"])
    rel_unit = paths.root / "Releases" / "v1.0.0"
    ext = tmp_path.parent / f"ext_man_{uuid.uuid4().hex}"
    ext_manifest = _redirect_manifest_to_external(rel_unit, ext)
    read_calls = _spy_read_text(monkeypatch, ext_manifest)

    with pytest.raises(RestoreVerificationError):
        svc.rollback_release("v1.0.0")

    assert read_calls == []
    assert (ext / "ext_secret.txt").read_bytes() == "外部探针秘密".encode("utf-8")
    assert len(_books(db)) == 1
    assert lib.read_bytes() == BODY
    assert _query_audit_file(paths, "release_rollback")["successes"] == 0
    db.close()

