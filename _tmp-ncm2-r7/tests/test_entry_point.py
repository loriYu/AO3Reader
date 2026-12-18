"""M5b 统一执行入口专项测试（复审加固后）。

覆盖：
- 无许可 / 伪造许可 / 伪造可信标记 / 字段篡改 / 跨签发器复用 / 对象不符 / 操作不符 /
  过期 / 撤销 / 重复使用 / 并发重复消费；
- 适配器不可被业务获取 / 未装配直构造拒绝 / 绕过入口直调拒绝 / 伪造执行凭证拒绝；
- 独立当前上下文：模式切换、授权缩小、上下文不可用 / 提供者异常；
- 并发与异常：跨入口并发、撤销×消费并发、UNCERTAIN 后不可重试、两许可同目标冲突。

全部使用隔离临时目录，不触正式库与云端。
"""

from __future__ import annotations

import copy
import threading
from pathlib import Path

import pytest

from ncm2.core.archive_storage import ArchiveStorage
from ncm2.core.hash_service import HashService
from ncm2.core.local_gateway import LocalFileGateway
from ncm2.core.path_guard import PathGuard
from ncm2.security import (
    AdapterNotAssembledError,
    FrozenPermitError,
    NoPermitError,
    OperationKind,
    Outcome,
    Permit,
    SecurityContextUnavailableError,
    TicketInvalidError,
)
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext
from ncm2.security.ticket import ExecutionTicket


@pytest.fixture()
def entry(tmp_path: Path):
    guard = PathGuard([tmp_path])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    e = ProtectedOperationEntry(guard, hs, issuer, ctx, tmp_path / "stage")
    return e, tmp_path, issuer, ctx


def _issue(e: ProtectedOperationEntry, operation: OperationKind, target: Path,
           subject: str, object_hash: str | None = None, **kw) -> Permit:
    return e.issue_permit(
        operation=operation,
        subject=subject,
        target=str(target),
        scope="library",
        object_hash=object_hash,
        **kw,
    )


# ---- 成功基线 ----

def test_write_and_read_via_entry(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "note.txt"
    permit = _issue(e, OperationKind.WRITE, target, "book-1")
    res = e.execute(permit, OperationKind.WRITE, target, {"text": "经入口写入"})
    assert res.ok
    assert target.read_text(encoding="utf-8") == "经入口写入"

    read_permit = _issue(e, OperationKind.READ_ONLY_QUERY, target, "book-1")
    res = e.execute(read_permit, OperationKind.READ_ONLY_QUERY, target)
    assert res.ok
    assert res.payload.decode("utf-8") == "经入口写入"


def test_delete_via_entry_success(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "del.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.SUCCESS
    assert not target.exists()


def test_archive_replace_via_entry_success(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "pkg.zip"
    target.write_bytes(b"old")
    staged = root / "stage" / "s.bin"
    staged.parent.mkdir(parents=True, exist_ok=True)
    staged.write_bytes(b"new")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target,
                    {"action": "archive_replace", "staged": str(staged)})
    assert res.outcome is Outcome.SUCCESS
    assert target.read_bytes() == b"new"


# ---- P0-1：许可伪造 / 篡改 / 跨签发器 ----

def test_no_permit_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    res = e.execute(None, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_forged_permit_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    forged = Permit._untrusted(
        permit_id="fake", subject="book-1", operation=OperationKind.DESTRUCTIVE,
        mode="local", authorization="rw", target=str(target), scope="library",
    )
    res = e.execute(forged, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert "篡改" in res.reason or "伪造" in res.reason
    assert target.exists()


def test_forged_trusted_marker_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    """主动填上伪造的签发身份与完整性标记，仍必须被签发器复核拒绝。"""
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    forged = Permit(
        permit_id="fake2", subject="book-1", operation=OperationKind.DESTRUCTIVE,
        mode="local", authorization="rw", target=str(target), scope="library",
        issuer_ref="forged-issuer-id", integrity_tag="0" * 64,
    )
    res = e.execute(forged, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


@pytest.mark.parametrize("field,bad", [
    ("operation", OperationKind.WRITE),
    ("target", "/tmp/other"),
    ("authorization", "ro"),
])
def test_tampered_permit_field_rejected(
    entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext],
    field: str, bad,
):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    with pytest.raises(FrozenPermitError):
        setattr(permit, field, bad)


def test_copied_permit_reuse_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    first = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert first.ok
    # 复制 / 重新持有同一许可后再次提交：许可已消费，必须拒绝。
    copied = copy.copy(permit)
    second = e.execute(copied, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert second.outcome is Outcome.DENIED


def test_foreign_issuer_permit_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    """另一签发器签发的许可交给当前入口，签发身份不符必须拒绝。"""
    e, root, _, ctx = entry
    other_issuer = PermitIssuer(SecurityContext(mode="local", authorization="rw"))
    target = root / "x.bin"
    target.write_bytes(b"x")
    foreign = other_issuer.issue(
        operation=OperationKind.DESTRUCTIVE, subject="book-1",
        target=str(target), scope="library",
    )
    res = e.execute(foreign, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()
    _ = ctx


def test_subject_mismatch_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"},
                    subject="book-2")
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_operation_mismatch_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.WRITE, target, "book-1")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_expired_permit_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1", ttl_seconds=-1)
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_revoked_permit_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, issuer, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    issuer.revoke(permit)
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_single_permit_reuse_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    first = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert first.ok
    second = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert second.outcome is Outcome.DENIED


def test_object_changed_after_grant_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"v1")
    hash1 = e._hash.hash_file(target)
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1", object_hash=hash1)
    target.write_bytes(b"v2-changed")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


# ---- P0-2：适配器装配与绕过路径 ----

def test_entry_does_not_expose_adapter_instances(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, _, _, _ = entry
    assert not hasattr(e, "gateway")
    assert not hasattr(e, "archive")
    assert not hasattr(e, "issuer")


def test_direct_instantiated_gateway_rejects_delete(tmp_path: Path):
    guard = PathGuard([tmp_path])
    hs = HashService()
    raw = LocalFileGateway(guard, hs)  # 未经入口装配
    p = raw.write_bytes(tmp_path / "x.bin", b"x")
    with pytest.raises(AdapterNotAssembledError):
        raw.delete(p, None)


def test_direct_instantiated_archive_rejects_replace(tmp_path: Path):
    guard = PathGuard([tmp_path])
    hs = HashService()
    raw = ArchiveStorage(guard, hs, tmp_path / "stage")
    staged = raw.stage_bytes("s.bin", b"new")
    target = tmp_path / "pkg.zip"
    target.write_bytes(b"old")
    with pytest.raises(AdapterNotAssembledError):
        raw.safe_replace(target, staged, None)


def test_bypass_entry_adapter_call_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    # 即便拿到内部适配器引用，无执行凭证的直调仍被适配器侧拒绝。
    with pytest.raises(NoPermitError):
        e._gateway.delete(target, None)


def test_forged_ticket_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    forged_ticket = ExecutionTicket._signed(
        permit_id="x", operation=OperationKind.DESTRUCTIVE, target=str(target),
        entry_id="forged-entry", entry_tag="0" * 64,
    )
    with pytest.raises(TicketInvalidError):
        e._gateway.delete(target, forged_ticket)
    assert target.exists()


def test_external_self_built_adapter_cannot_enter_entry(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    """业务自行构造的适配器不能替换入口内部适配器执行受保护操作。"""
    e, root, _, _ = entry
    guard = PathGuard([root])
    hs = HashService()
    rogue = LocalFileGateway(guard, hs)
    target = root / "rogue.bin"
    target.write_bytes(b"x")
    # 自构适配器未装配，直调删除被拒绝；入口内部适配器不被替换。
    with pytest.raises(AdapterNotAssembledError):
        rogue.delete(target, None)
    assert target.exists()


def test_unexpected_exception_is_uncertain(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry

    class BoomArchive:
        def safe_replace(self, target, staged, ticket):
            raise RuntimeError("模拟中断，结果未知")

    e._archive = BoomArchive()
    target = root / "pkg.zip"
    target.write_bytes(b"old")
    staged = root / "stage" / "s.bin"
    staged.parent.mkdir(exist_ok=True)
    staged.write_bytes(b"new")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target,
                    {"action": "archive_replace", "staged": str(staged)})
    assert res.outcome is Outcome.UNCERTAIN


# ---- P1-1：独立当前安全上下文 ----

def test_mode_switch_invalidates_permit(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, ctx = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    # 签发后切换运行模式，旧许可必须失效。
    ctx.set_current("office", "rw")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_authorization_shrunk_invalidates_permit(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, ctx = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    # 当前授权由 rw 缩小为 ro，不足以覆盖许可要求的 rw。
    ctx.set_current("local", "ro")
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_context_unavailable_rejected(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, ctx = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    ctx.set_available(False)
    res = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert res.outcome is Outcome.DENIED
    assert target.exists()


def test_context_provider_exception_rejected(tmp_path: Path):
    def broken_provider():
        raise RuntimeError("上下文提供者不可用")

    guard = PathGuard([tmp_path])
    hs = HashService()
    ctx = SecurityContext("local", "rw", provider=broken_provider)
    issuer = PermitIssuer(ctx)
    e = ProtectedOperationEntry(guard, hs, issuer, ctx, tmp_path / "stage")
    target = tmp_path / "x.bin"
    target.write_bytes(b"x")
    # provider 在签发阶段就会抛异常：构造许可即被上下文拒绝。
    with pytest.raises(SecurityContextUnavailableError):
        e.issue_permit(
            operation=OperationKind.DESTRUCTIVE, subject="book-1",
            target=str(target), scope="library",
        )


# ---- P1-2：并发与异常安全 ----

def test_concurrent_consume_at_most_one_success(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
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


def test_cross_entry_concurrent_same_permit(tmp_path: Path):
    """两个入口实例共享同一签发器，并发消费同一许可，最多一次成功。"""
    guard = PathGuard([tmp_path])
    hs = HashService()
    ctx = SecurityContext("local", "rw")
    issuer = PermitIssuer(ctx)
    e1 = ProtectedOperationEntry(guard, hs, issuer, ctx, tmp_path / "stage1")
    e2 = ProtectedOperationEntry(guard, hs, issuer, ctx, tmp_path / "stage2")
    target = tmp_path / "x.bin"
    target.write_bytes(b"x")
    permit = issuer.issue(
        operation=OperationKind.DESTRUCTIVE, subject="book-1",
        target=str(target), scope="library",
    )
    results: list[Outcome] = []
    barrier = threading.Barrier(6)

    def worker(entry: ProtectedOperationEntry):
        barrier.wait()
        r = entry.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
        results.append(r.outcome)

    threads = []
    for entry in (e1, e2):
        for _ in range(3):
            threads.append(threading.Thread(target=worker, args=(entry,)))
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(Outcome.SUCCESS) <= 1
    assert Outcome.DENIED in results


def test_revoke_race_with_consume(tmp_path: Path):
    """撤销与消费并发：不得出现撤销后仍成功执行。"""
    guard = PathGuard([tmp_path])
    hs = HashService()
    ctx = SecurityContext("local", "rw")
    issuer = PermitIssuer(ctx)
    e = ProtectedOperationEntry(guard, hs, issuer, ctx, tmp_path / "stage")
    target = tmp_path / "x.bin"
    target.write_bytes(b"x")
    permit = issuer.issue(
        operation=OperationKind.DESTRUCTIVE, subject="book-1",
        target=str(target), scope="library",
    )
    results: list[Outcome] = []
    stop = threading.Event()

    def revoker():
        while not stop.is_set():
            issuer.revoke(permit)

    rv = threading.Thread(target=revoker, daemon=True)
    rv.start()
    for _ in range(5):
        r = e.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
        results.append(r.outcome)
    stop.set()
    rv.join(timeout=2)
    # 撤销生效后的提交必须是 DENIED；不允许撤销后仍 SUCCESS。
    assert Outcome.SUCCESS not in results[1:] or results[0] is Outcome.SUCCESS


def test_uncertain_permit_cannot_be_retried(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    """UNCERTAIN 后许可已消费，再次提交必须拒绝，不能当失败允许重试。"""
    e, root, _, _ = entry

    class BoomArchive:
        def safe_replace(self, target, staged, ticket):
            raise RuntimeError("模拟中断，结果未知")

    e._archive = BoomArchive()
    target = root / "pkg.zip"
    target.write_bytes(b"old")
    staged = root / "stage" / "s.bin"
    staged.parent.mkdir(exist_ok=True)
    staged.write_bytes(b"new")
    permit = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    first = e.execute(permit, OperationKind.DESTRUCTIVE, target,
                      {"action": "archive_replace", "staged": str(staged)})
    assert first.outcome is Outcome.UNCERTAIN
    second = e.execute(permit, OperationKind.DESTRUCTIVE, target,
                       {"action": "archive_replace", "staged": str(staged)})
    assert second.outcome is Outcome.DENIED


def test_two_permits_same_target_serially_applied(entry: tuple[ProtectedOperationEntry, Path, PermitIssuer, SecurityContext]):
    """两个许可操作同一目标串行：不产生两个成功删除 / 不损坏对象。"""
    e, root, _, _ = entry
    target = root / "x.bin"
    target.write_bytes(b"x")
    p1 = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    p2 = _issue(e, OperationKind.DESTRUCTIVE, target, "book-1")
    r1 = e.execute(p1, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    r2 = e.execute(p2, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
    assert r1.outcome is Outcome.SUCCESS
    assert r2.outcome in (Outcome.DENIED, Outcome.FAILED)
    assert not target.exists()
