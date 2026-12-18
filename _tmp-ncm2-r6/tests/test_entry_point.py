"""M5b 统一执行入口专项测试。

覆盖：无许可 / 伪造许可 / 对象不符 / 操作不符 / 过期 / 撤销 / 重复使用 / 并发重复消费 /
适配器不可被业务获取 / 直接实例化适配器拒绝 / 绕过入口拒绝 / 授权后对象变化拒绝 /
未装配拒绝 / 异常中断状态不确定。全部使用隔离临时目录，不触正式库与云端。
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from ncm2.core.archive_storage import ArchiveStorage
from ncm2.core.hash_service import HashService
from ncm2.core.local_gateway import LocalFileGateway
from ncm2.core.path_guard import PathGuard
from ncm2.security import (
    AdapterNotAssembledError,
    NoPermitError,
    OperationKind,
    Permit,
)
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.result import Outcome


@pytest.fixture()
def entry(tmp_path: Path):
    guard = PathGuard([tmp_path])
    hs = HashService()
    gateway = LocalFileGateway(guard, hs, assembled=True)
    archive = ArchiveStorage(guard, hs, tmp_path / "stage", assembled=True)
    issuer = PermitIssuer(mode="local", authorization="rw")
    e = ProtectedOperationEntry(guard, hs, gateway, archive, issuer)
    return e, tmp_path, issuer


def _issue(e: ProtectedOperationEntry, issuer: PermitIssuer, operation: OperationKind,
            target: Path, subject: str, object_hash: str | None = None, **kw) -> Permit:
    return e.issue_permit(
        operation=operation,
        subject=subject,
        target=str(target),
        scope="library",
        object_hash=object_hash,
        **kw,
    )


# ---- 成功基线 ----

def test_write_and_read_via_entry(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer]):
    e, root, _ = entry
    target = root / "note.txt"
    permit = _issue(e, e._issuer, OperationKind.WRITE, target, "book-1")
    res = e.execute(permit, OperationKind.WRITE, target, {"text": "经入口写入"})
    assert res.ok
    assert target.read_text(encoding="utf-8") == "经入口写入"

    read_permit = _issue(e, e._issuer, OperationKind.READ_ONLY_QUERY, target, "book-1")
    res = e.execute(read_permit, OperationKind.READ_ONLY_QUERY, target)
    assert res.ok
    assert res.payload.decode("utf-8") == "经入口写入"


def test_delete_via_entry_success(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer]):
    e, root, _ = entry
    target = root / "del.bin"
    target.write_bytes(b"x")
    permit = _issue(e, e._issuer, OperationKind.DESTRUCTIVE, target, "book-1")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.SUCCESS
    assert not target.exists()


# ---- 拒绝场景 ----

def test_no_permit_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer]):
    e, root, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    res = e.execute(None, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_forged_permit_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer]):
    e, root, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    forged = Permit(
        permit_id="fake", subject="book-1", operation=OperationKind.DESTRUCTIVE,
        mode="local", authorization="rw", target=str(target), scope="library",
    )
    res = e.execute(forged, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert "伪造" in res.reason
    assert target.exists()


def test_subject_mismatch_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer]):
    e, root, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, e._issuer, OperationKind.DESTRUCTIVE, target, "book-1")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"},
                    subject="book-2")
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_operation_mismatch_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer]):
    e, root, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, e._issuer, OperationKind.WRITE, target, "book-1")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_expired_permit_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer]):
    e, root, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, e._issuer, OperationKind.DESTRUCTIVE, target, "book-1",
                     ttl_seconds=-1)
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_revoked_permit_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer]):
    e, root, issuer = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, issuer, OperationKind.DESTRUCTIVE, target, "book-1")
    issuer.revoke(permit)
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_single_permit_reuse_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer]):
    e, root, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, e._issuer, OperationKind.DESTRUCTIVE, target, "book-1")
    first = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert first.ok
    second = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert second.outcome is Outcome.DENIED


def test_concurrent_consume_at_most_one_success(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer]):
    e, root, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, e._issuer, OperationKind.DESTRUCTIVE, target, "book-1")
    results: list[Outcome] = []
    barrier = threading.Barrier(8)

    def worker():
        barrier.wait()
        r = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
        results.append(r.outcome)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(Outcome.SUCCESS) <= 1
    assert Outcome.DENIED in results


def test_entry_does_not_expose_adapter_instances(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer]):
    e, _, _ = entry
    # 业务接口上不出现适配器公开属性。
    assert not hasattr(e, "gateway")
    assert not hasattr(e, "archive")
    assert not hasattr(e, "issuer")


def test_direct_instantiated_adapter_rejects_destructive(tmp_path: Path):
    guard = PathGuard([tmp_path])
    hs = HashService()
    raw = LocalFileGateway(guard, hs)  # 未经入口装配
    p = raw.write_bytes(tmp_path / "x.bin", b"x")
    with pytest.raises(AdapterNotAssembledError):
        raw.delete(p, None)


def test_bypass_entry_adapter_call_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer]):
    e, root, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    # 即便拿到内部适配器引用，无许可的受保护调用仍被适配器侧拒绝。
    with pytest.raises(NoPermitError):
        e._gateway.delete(target, None)


def test_object_changed_after_grant_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer]):
    e, root, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"v1")
    hash1 = e._hash.hash_file(target)
    permit = _issue(e, e._issuer, OperationKind.DESTRUCTIVE, target, "book-1",
                     object_hash=hash1)
    # 授权后对象被替换。
    target.write_bytes(b"v2-changed")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_unassembled_archive_adapter_rejects(tmp_path: Path):
    guard = PathGuard([tmp_path])
    hs = HashService()
    raw = ArchiveStorage(guard, hs, tmp_path / "stage")  # assembled=False
    staged = raw.stage_bytes("s.bin", b"new")
    target = tmp_path / "pkg.zip"
    target.write_bytes(b"old")
    with pytest.raises(AdapterNotAssembledError):
        raw.safe_replace(target, staged, None)


def test_unexpected_exception_is_uncertain(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer]):
    e, root, _ = entry

    class BoomArchive:
        def safe_replace(self, target, staged, permit):
            raise RuntimeError("模拟中断，结果未知")

    e._archive = BoomArchive()
    target = root / "pkg.zip"
    target.write_bytes(b"old")
    staged = root / "stage" / "s.bin"
    staged.parent.mkdir(exist_ok=True)
    staged.write_bytes(b"new")
    permit = _issue(e, e._issuer, OperationKind.DESTRUCTIVE, target, "book-1")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target,
                    {"action": "archive_replace", "staged": str(staged)})
    assert res.outcome is Outcome.UNCERTAIN
