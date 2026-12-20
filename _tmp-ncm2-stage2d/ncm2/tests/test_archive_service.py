"""批次 C1–C3 测试：本地归档、版本留痕与一致性核验。

隔离临时目录 + 隔离 SQLite；不触正式库、正式资料目录与云端。
副本写入 / 读取全部经 M5b 统一入口；失败场景不得误报成功，也不得丢失源资料。
"""

from __future__ import annotations

import contextlib
import inspect
import threading
from datetime import datetime
from pathlib import Path

import pytest

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.archive_service import ArchiveService
from ncm2.library.orm import (
    ARCHIVE_KIND_CHANGED,
    ARCHIVE_KIND_DUPLICATE,
    ARCHIVE_KIND_INITIAL,
    ARCHIVE_STATUS_MISMATCH,
    ARCHIVE_STATUS_MISSING,
    ARCHIVE_STATUS_PENDING,
    ARCHIVE_STATUS_VERIFIED,
    ArchiveEntryRow,
)
from ncm2.library.seed import seed_sample
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext
from ncm2.security.permit import OperationKind

BID1 = "a10000000000000000000000000001"
BID2 = "a10000000000000000000000000002"
GHOST = "ffffffffffffffffffffffffffffffff"


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path,
        library=tmp_path / "Library",
        archive=tmp_path / "Archive",
        temp=tmp_path / "Temp",
        db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db",
        logs=tmp_path / "logs",
    )


def _make_entry(paths: Ncm2Paths, db: Database) -> ProtectedOperationEntry:
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    return ProtectedOperationEntry(guard, hs, issuer, ctx, paths.temp, database=db, isolated_test=True)


@pytest.fixture()
def env(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    seed_sample(db)
    entry = _make_entry(paths, db)
    svc = ArchiveService(db, entry, paths)
    yield db, entry, svc, paths
    db.close()


def _put_source(paths: Ncm2Paths, bid: str, content: bytes) -> Path:
    p = paths.library / f"{bid}.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    return p


# ---- C1：正常归档 ----

def test_archive_ok_copies_verified_copy_keeps_source(env):
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "正文第一段\n正文第二段\n".encode("utf-8"))
    source_bytes = source.read_bytes()

    res = svc.archive(BID1, str(source))
    assert res.ok, res.reason
    payload = res.payload
    assert payload["kind"] == ARCHIVE_KIND_INITIAL
    assert payload["version_no"] == 1
    assert payload["changed"] is True

    copy = Path(payload["archive_path"])
    assert copy.exists()
    assert copy.read_bytes() == source_bytes
    # 源资料未被删除或改动。
    assert source.exists()
    assert source.read_bytes() == source_bytes

    entries = svc.list_entries(BID1)
    assert len(entries) == 1
    e = entries[0]
    assert e.status == ARCHIVE_STATUS_VERIFIED
    assert e.source_sha256 == e.archive_sha256
    assert e.kind == ARCHIVE_KIND_INITIAL
    assert e.version_no == 1


def test_archive_preview_does_not_write_copy(env):
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "预览不落副本".encode("utf-8"))
    change = svc.preview_archive(BID1, str(source))

    assert change.status == "ok"
    assert change.kind == ARCHIVE_KIND_INITIAL
    assert change.version_no == 1
    assert list(paths.archive.rglob("*")) == []
    assert svc.list_entries(BID1) == []


# ---- 身份 / 路径 / 缺失拒绝 ----

def test_archive_unknown_book_rejected(env):
    db, _entry, svc, paths = env
    source = _put_source(paths, GHOST, "x".encode())
    res = svc.archive(GHOST, str(source))
    assert not res.ok
    assert res.outcome.value == "denied"
    assert svc.list_entries(GHOST) == []


def test_archive_missing_source_rejected(env):
    db, _entry, svc, paths = env
    missing = paths.library / "nope.txt"
    res = svc.archive(BID1, str(missing))
    assert not res.ok
    assert res.outcome.value == "denied"
    assert list(paths.archive.rglob("*")) == []


def test_archive_outside_library_rejected(env):
    db, _entry, svc, paths = env
    # 归档目录不作为源位置。
    outside = paths.archive / "leak.txt"
    outside.parent.mkdir(parents=True, exist_ok=True)
    outside.write_bytes(b"leak")
    res = svc.archive(BID1, str(outside))
    assert not res.ok
    assert res.outcome.value == "denied"
    # 未在归档目录为本资料生成副本。
    assert not (paths.archive / BID1).exists()


def test_archive_directory_source_rejected(env):
    db, _entry, svc, paths = env
    res = svc.archive(BID1, str(paths.library))
    assert not res.ok
    assert res.outcome.value == "denied"


# ---- 归档前内容变化 / 并发冲突 ----

def test_archive_rejects_if_source_changed_since_preview(env):
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "旧内容".encode("utf-8"))
    old_sha = HashService().hash_file(source)

    source.write_bytes("新内容被改动".encode("utf-8"))
    res = svc.archive(BID1, str(source), expected_sha256=old_sha)
    assert not res.ok
    assert res.outcome.value == "denied"
    assert "变化" in res.reason
    assert list(paths.archive.rglob("*")) == []


# ---- 重复归档：内容未变化 ----

def test_duplicate_archive_reuses_existing_copy(env):
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "重复内容".encode("utf-8"))
    first = svc.archive(BID1, str(source))
    assert first.ok
    first_path = first.payload["archive_path"]

    second = svc.archive(BID1, str(source))
    assert second.ok
    assert second.payload["changed"] is False
    assert second.payload["kind"] == ARCHIVE_KIND_DUPLICATE
    # 复用既有副本，不新建第二份归档。
    assert second.payload["archive_path"] == first_path

    entries = svc.list_entries(BID1)
    assert len(entries) == 2
    dup = entries[-1]
    assert dup.kind == ARCHIVE_KIND_DUPLICATE
    assert dup.status == ARCHIVE_STATUS_VERIFIED
    assert dup.archive_path == first_path
    copies = list(paths.archive.rglob("*.txt"))
    assert len(copies) == 1


# ---- 多版本：内容变化产生新版本 ----

def test_changed_content_creates_new_version_with_parent_link(env):
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "版本一".encode("utf-8"))
    v1 = svc.archive(BID1, str(source))
    assert v1.ok
    v1_entry = svc.list_entries(BID1)[0]

    source.write_bytes("版本二·内容已变".encode("utf-8"))
    v2 = svc.archive(BID1, str(source))
    assert v2.ok, v2.reason
    assert v2.payload["kind"] == ARCHIVE_KIND_CHANGED
    assert v2.payload["version_no"] == 2

    entries = svc.list_entries(BID1)
    assert len(entries) == 2
    e1, e2 = entries
    assert e1.version_no == 1
    assert e2.version_no == 2
    assert e2.parent_entry_id == e1.entry_id
    assert e1.archive_path != e2.archive_path
    # 两份副本都保留。
    assert Path(e1.archive_path).exists()
    assert Path(e2.archive_path).exists()


# ---- 归档目标已存在：未经确认不覆盖 ----

def test_existing_archive_target_not_overwritten(env):
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "第一版".encode("utf-8"))
    v1 = svc.archive(BID1, str(source))
    assert v1.ok

    # 改成第二版，并在 v2 目标路径手工预置占位文件，模拟既有归档内容。
    source.write_bytes("第二版".encode("utf-8"))
    preview = svc.preview_archive(BID1, str(source))
    assert preview.kind == ARCHIVE_KIND_CHANGED
    target = paths.archive / BID1 / f"v{preview.version_no}_{preview.sha256[:8]}.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes("既有归档内容，不得被覆盖".encode("utf-8"))

    res = svc.archive(BID1, str(source))
    assert not res.ok
    assert res.outcome.value == "denied"
    assert "已存在" in res.reason
    assert target.read_bytes() == "既有归档内容，不得被覆盖".encode("utf-8")


# ---- C3：一致性核验 ----

def test_verify_detects_missing_copy(env):
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "待核验".encode("utf-8"))
    svc.archive(BID1, str(source))
    entry = svc.list_entries(BID1)[0]
    Path(entry.archive_path).unlink()

    views = svc.verify_book(BID1)
    assert views[0].status == ARCHIVE_STATUS_MISSING
    assert "缺失" in views[0].note


def test_verify_detects_mismatched_copy(env):
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "原始正文".encode("utf-8"))
    svc.archive(BID1, str(source))
    entry = svc.list_entries(BID1)[0]
    # 副本被外部改动：回读哈希应与记录不符。
    Path(entry.archive_path).write_bytes("被篡改的副本内容".encode("utf-8"))

    views = svc.verify_book(BID1)
    assert views[0].status == ARCHIVE_STATUS_MISMATCH


def test_verify_confirms_verified_copy(env):
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "一致副本".encode("utf-8"))
    svc.archive(BID1, str(source))

    views = svc.verify_book(BID1)
    assert views[0].status == ARCHIVE_STATUS_VERIFIED


def test_failed_verification_not_marked_success(env):
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "正文".encode("utf-8"))
    svc.archive(BID1, str(source))
    Path(svc.list_entries(BID1)[0].archive_path).unlink()

    views = svc.verify_book(BID1)
    # 核验失败不得标成 verified。
    assert all(v.status != ARCHIVE_STATUS_VERIFIED for v in views)


# ---- 隔离边界：副本只落隔离 Archive ----

def test_copies_stay_inside_isolated_archive(env, tmp_path: Path):
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "边界".encode("utf-8"))
    res = svc.archive(BID1, str(source))
    assert res.ok
    copy = Path(res.payload["archive_path"])
    assert tmp_path in copy.parents
    assert paths.archive in copy.parents


# ---- fix1 P1-1：目录创建必须经 M5b，服务层不得直接 mkdir ----

def test_service_source_has_no_direct_mkdir():
    """归档服务源码不得出现直接建目录 / 文件写删副作用调用（注释除外）。"""
    src = Path(inspect.getsourcefile(ArchiveService)).read_text(encoding="utf-8")
    code_lines = [ln for ln in src.splitlines() if not ln.strip().startswith("#")]
    code = "\n".join(code_lines)
    for forbidden in ("mkdir(", "makedirs(", "unlink(", "os.replace", "shutil.copy"):
        assert forbidden not in code, f"服务层出现直接文件副作用调用: {forbidden}"


def test_write_without_permit_does_not_create_archive_dir(env):
    """无合法许可时，入口拒绝写入，且不得在隔离 Archive 内创建目标目录。"""
    db, entry, svc, paths = env
    target = paths.archive / BID1 / "v1_deadbeef.txt"
    res = entry.execute(None, OperationKind.WRITE, str(target), payload={"data": b"x"})
    assert not res.ok
    assert res.outcome.value == "denied"
    assert not target.parent.exists()


# ---- fix1 P1-2：duplicate 复用前必须核验共享副本真实状态 ----

def test_duplicate_after_copy_deleted_rejects_false_success(env):
    """首次归档后删除共享副本，再次归档同源文件不得返回虚假成功。"""
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "删除副本后重复归档".encode("utf-8"))
    first = svc.archive(BID1, str(source))
    assert first.ok
    copy = Path(first.payload["archive_path"])
    copy.unlink()

    second = svc.archive(BID1, str(source))
    assert not second.ok
    assert second.outcome.value != "success"
    # 不得为复用失败重建 / 覆盖副本。
    assert not copy.exists()
    entries = svc.list_entries(BID1)
    dup = [e for e in entries if e.kind == ARCHIVE_KIND_DUPLICATE]
    assert dup
    assert dup[0].status == ARCHIVE_STATUS_MISSING
    assert all(e.status != ARCHIVE_STATUS_VERIFIED for e in dup)


def test_duplicate_after_copy_tampered_rejects_false_success(env):
    """首次归档后篡改共享副本，再次归档不得记成功，也不静默覆盖旧副本。"""
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "篡改副本后重复归档".encode("utf-8"))
    first = svc.archive(BID1, str(source))
    assert first.ok
    copy = Path(first.payload["archive_path"])
    copy.write_bytes("被篡改的共享副本".encode("utf-8"))

    second = svc.archive(BID1, str(source))
    assert not second.ok
    assert second.outcome.value != "success"
    # 旧副本保留被篡改内容，未被静默覆盖。
    assert copy.read_bytes() == "被篡改的共享副本".encode("utf-8")
    entries = svc.list_entries(BID1)
    dup = [e for e in entries if e.kind == ARCHIVE_KIND_DUPLICATE]
    assert dup
    assert dup[0].status == ARCHIVE_STATUS_MISMATCH


def test_verify_detects_damaged_shared_duplicate_copy(env):
    """duplicate 共享副本损坏后，verify_book 不得跳过 duplicate，两条都须识别。"""
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "共享副本损坏核验".encode("utf-8"))
    svc.archive(BID1, str(source))
    second = svc.archive(BID1, str(source))
    assert second.ok  # 健康时复用正常
    copy = Path(second.payload["archive_path"])
    copy.write_bytes("损坏的共享副本".encode("utf-8"))

    views = svc.verify_book(BID1)
    assert len(views) == 2
    assert all(v.status == ARCHIVE_STATUS_MISMATCH for v in views)


# ---- fix1 P2-1：留痕异常分阶段状态与补偿恢复 ----

def test_pending_entry_reconciled_after_restart(env):
    """模拟中断后条目停留 pending；重启补偿核验健康副本转 verified。"""
    db, entry, svc, paths = env
    source = _put_source(paths, BID1, "中断后补偿核验".encode("utf-8"))
    res = svc.archive(BID1, str(source))
    assert res.ok
    entry_id = svc.list_entries(BID1)[0].entry_id

    with db.session() as s:
        row = s.get(ArchiveEntryRow, entry_id)
        row.status = ARCHIVE_STATUS_PENDING
        row.note = "模拟中断：待补偿核验"

    # 模拟重启：新建服务实例，走补偿流程。
    svc2 = ArchiveService(db, entry, paths)
    views = svc2.reconcile_pending(BID1)
    assert views[0].status == ARCHIVE_STATUS_VERIFIED


def test_reconcile_pending_damaged_copy_marked_mismatch(env):
    """pending 条目对应副本损坏，补偿核验标 mismatch，不自动删除文件。"""
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "待核验副本被损坏".encode("utf-8"))
    res = svc.archive(BID1, str(source))
    assert res.ok
    copy = Path(res.payload["archive_path"])
    entry_id = svc.list_entries(BID1)[0].entry_id

    with db.session() as s:
        row = s.get(ArchiveEntryRow, entry_id)
        row.status = ARCHIVE_STATUS_PENDING
    copy.write_bytes("损坏内容".encode("utf-8"))

    views = svc.reconcile_pending(BID1)
    assert views[0].status == ARCHIVE_STATUS_MISMATCH
    # 身份不可确认的副本保留，未被自动删除。
    assert copy.exists()


def test_db_commit_failure_returns_uncertain_and_keeps_copy(env, monkeypatch):
    """副本已写盘但留痕提交失败：不得返回成功，副本保留、源资料保留、不产生 verified 记录。"""
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "留痕提交失败".encode("utf-8"))
    real_factory = db._session_factory
    lock = db._lock

    @contextlib.contextmanager
    def failing_session():
        with lock:
            s = real_factory()
            try:
                yield s
                # 仅在存在未提交改动的写事务上模拟提交失败；只读查询放行。
                if s.new or s.dirty or s.deleted:
                    raise OSError("模拟数据库提交失败")
                s.commit()
            except Exception:
                s.rollback()
                raise
            finally:
                s.close()

    monkeypatch.setattr(db, "session", failing_session)

    res = svc.archive(BID1, str(source))
    assert not res.ok
    assert res.outcome.value in ("uncertain", "failed")
    # 副本保留在盘上，未被自动删除；源资料未丢失。
    copies = list(paths.archive.rglob("*.txt"))
    assert len(copies) == 1
    assert source.exists()
    # 未产生 verified 留痕。
    assert all(e.status != ARCHIVE_STATUS_VERIFIED for e in svc.list_entries(BID1))


# ---- fix2 P1-1：创建式受控写入，禁止并发覆盖目标副本 ----

def _first_archive(svc, paths, bid: str, content: bytes):
    source = _put_source(paths, bid, content)
    res = svc.archive(bid, str(source))
    assert res.ok, res.reason
    entry = svc.list_entries(bid)[0]
    return source, entry


def test_second_archive_same_target_rejected_and_bytes_kept(env):
    """目标原本已存在：归档拒绝，原文件字节与哈希保持不变。"""
    import hashlib

    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "第一版内容".encode("utf-8"))
    first = svc.archive(BID1, str(source))
    assert first.ok

    # 改成第二版，派生出 v2 目标路径，并预置占位既有归档内容。
    source.write_bytes("第二版内容".encode("utf-8"))
    preview = svc.preview_archive(BID1, str(source))
    assert preview.kind == ARCHIVE_KIND_CHANGED
    target = paths.archive / BID1 / f"v{preview.version_no}_{preview.sha256[:8]}.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes("既有归档内容，不得被覆盖".encode("utf-8"))
    before = target.read_bytes()
    before_hash = hashlib.sha256(before).hexdigest()

    res = svc.archive(BID1, str(source))
    assert not res.ok
    assert res.outcome.value == "denied"
    after = target.read_bytes()
    assert after == before
    assert hashlib.sha256(after).hexdigest() == before_hash


def test_concurrent_archive_same_target_at_most_one_wins(env):
    """两个并发归档同一资料同一版本目标：最多一个成功，失败者拒绝，成功副本不被覆盖。"""
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "并发归档同一目标".encode("utf-8"))
    expected = source.read_bytes()
    results: list[object] = []
    barrier = threading.Barrier(2)

    def worker():
        barrier.wait()
        r = svc.archive(BID1, str(source))
        results.append(r)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    successes = [r for r in results if r.ok]
    assert len(successes) <= 1
    # 至少一个失败者被拒绝（denied / failed），不得两个都成功覆盖同一目标。
    assert any(not r.ok for r in results)
    copies = list(paths.archive.rglob("*.txt"))
    assert len(copies) >= 1
    for c in copies:
        # 落盘副本字节必须等于源内容，不得被第二个任务覆盖成半截 / 其他内容。
        assert c.read_bytes() == expected


def test_gateway_create_only_rejects_existing_target(env):
    """适配器创建式写入：目标已存在抛 TargetExistsError，原文件不改。"""
    from ncm2.security.errors import TargetExistsError

    db, entry, _svc, paths = env
    gw = entry._gateway  # 入口内部装配的受控适配器
    target = paths.archive / BID1 / "v1_preset.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"old")
    with pytest.raises(TargetExistsError):
        gw.write_bytes_new(target, b"new")
    assert target.read_bytes() == b"old"


# ---- fix2 P1-2：空 / 非法哈希不得记 verified ----

def _rewrite_entry_hash(db, entry_id: str, *, archive_sha: str, source_sha: str, status=None):
    with db.session() as s:
        row = s.get(ArchiveEntryRow, entry_id)
        row.archive_sha256 = archive_sha
        row.source_sha256 = source_sha
        if status is not None:
            row.status = status


def test_empty_archive_sha_not_verified(env):
    db, _entry, svc, paths = env
    _source, entry = _first_archive(svc, paths, BID1, "空副本哈希".encode("utf-8"))
    _rewrite_entry_hash(db, entry.entry_id, archive_sha="", source_sha=entry.source_sha256)
    views = svc.verify_book(BID1)
    assert all(v.status != ARCHIVE_STATUS_VERIFIED for v in views)
    assert views[0].status == ARCHIVE_STATUS_MISMATCH


def test_empty_source_sha_not_verified(env):
    db, _entry, svc, paths = env
    _source, entry = _first_archive(svc, paths, BID1, "空源哈希".encode("utf-8"))
    _rewrite_entry_hash(db, entry.entry_id, archive_sha=entry.archive_sha256, source_sha="")
    views = svc.verify_book(BID1)
    assert all(v.status != ARCHIVE_STATUS_VERIFIED for v in views)
    assert views[0].status == ARCHIVE_STATUS_MISMATCH


def test_bad_archive_sha_format_not_verified(env):
    db, _entry, svc, paths = env
    _source, entry = _first_archive(svc, paths, BID1, "非法副本哈希".encode("utf-8"))
    _rewrite_entry_hash(
        db, entry.entry_id, archive_sha="a" * 63, source_sha=entry.source_sha256
    )
    views = svc.verify_book(BID1)
    assert views[0].status == ARCHIVE_STATUS_MISMATCH


def test_bad_source_sha_format_not_verified(env):
    db, _entry, svc, paths = env
    _source, entry = _first_archive(svc, paths, BID1, "非法源哈希".encode("utf-8"))
    _rewrite_entry_hash(
        db, entry.entry_id, archive_sha=entry.archive_sha256, source_sha="z" * 64
    )
    views = svc.verify_book(BID1)
    assert views[0].status == ARCHIVE_STATUS_MISMATCH


def test_mismatch_empty_hash_stays_mismatch_after_verify(env):
    """原本 mismatch 的空哈希记录，经 verify_book 后仍不得翻成 verified。"""
    db, _entry, svc, paths = env
    _source, entry = _first_archive(svc, paths, BID1, "空哈希不翻盘".encode("utf-8"))
    _rewrite_entry_hash(
        db, entry.entry_id, archive_sha="", source_sha="",
        status=ARCHIVE_STATUS_MISMATCH,
    )
    views = svc.verify_book(BID1)
    assert views[0].status == ARCHIVE_STATUS_MISMATCH


# ---- fix2 P2：_mark_verified 不得静默成功 ----

def test_mark_verified_pending_transitions_to_verified(env):
    db, _entry, svc, paths = env
    _source, entry = _first_archive(svc, paths, BID1, "pending 转 verified".encode("utf-8"))
    with db.session() as s:
        s.get(ArchiveEntryRow, entry.entry_id).status = ARCHIVE_STATUS_PENDING
    svc._mark_verified(entry.entry_id)
    assert svc.list_entries(BID1)[0].status == ARCHIVE_STATUS_VERIFIED


def test_mark_verified_missing_entry_raises(env):
    db, _entry, svc, paths = env
    with pytest.raises(RuntimeError, match="不存在"):
        svc._mark_verified("nonexistent-entry-id")


def test_mark_verified_non_pending_not_overwritten(env):
    db, _entry, svc, paths = env
    _source, entry = _first_archive(svc, paths, BID1, "非 pending 不改写".encode("utf-8"))
    with db.session() as s:
        s.get(ArchiveEntryRow, entry.entry_id).status = ARCHIVE_STATUS_MISMATCH
    with pytest.raises(RuntimeError, match="仅 pending"):
        svc._mark_verified(entry.entry_id)
    assert svc.list_entries(BID1)[0].status == ARCHIVE_STATUS_MISMATCH


def test_mark_verified_commit_failure_not_false_success(env, monkeypatch):
    """留痕提交失败：不得误报归档成功，条目停留 pending。"""
    db, _entry, svc, paths = env
    source = _put_source(paths, BID1, "状态转换提交失败".encode("utf-8"))
    real_factory = db._session_factory
    lock = db._lock

    @contextlib.contextmanager
    def failing_session():
        with lock:
            s = real_factory()
            try:
                yield s
                if s.new or s.dirty or s.deleted:
                    raise OSError("模拟提交失败")
                s.commit()
            except Exception:
                s.rollback()
                raise
            finally:
                s.close()

    monkeypatch.setattr(db, "session", failing_session)
    res = svc.archive(BID1, str(source))
    assert not res.ok
    assert res.outcome.value in ("uncertain", "failed")
    assert all(e.status != ARCHIVE_STATUS_VERIFIED for e in svc.list_entries(BID1))
