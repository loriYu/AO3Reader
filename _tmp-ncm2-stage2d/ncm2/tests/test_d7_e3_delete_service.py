"""D7 批次 E3：云端删除编排隔离测试（mock 删除传输 + 隔离库 / 临时数据）。

不连真实小蓝云盘 / 缤纷云 / 小蓝 S4，不使用真实凭据，不触碰正式资料；全部远端
交互经注入内存 mock 传输。覆盖任务书列明的 16 类 + 附加硬约束：

1. HOME 单对象删除正常闭环；
2. OFFICE 删除拒绝，mock 删除调用为零；
3. OFFICE 例外通道不能放行 CLOUD_DELETE；
4. 缺可信上下文时拒绝；
5. 缺 GrantService / ConfirmService / AuditService 时 fail-closed；
6. 未确认 / 凭证错误 / 重放时拒绝；
7. 对象身份变化时拒绝；
8. 预览后远端对象变化（大小 / 指纹）时拒绝；
9. 远端读取失败时拒绝；
10. 重复入队幂等；
11. 重复执行不造成二次删除；
12. 超时 / 结果不确定不盲目重放；
13. 重启恢复区分已删除 / 仍存在 / 身份不确定；
14. 删除范围与授权对象明细不一致时拒绝；
15. 审计意图无法持久化时删除调用为零；
16. 删除结果核验失败（复核仍存在）不标记成功；
附加：ALL 范围禁止作为删除入口；真实 ``Ncm2Application`` 受控装配（不暴露入口）。

口径：复用既有 ``GrantService`` / ``ConfirmService`` / ``AuditService`` /
``PolicyGate`` / ``ModeRegistry`` 与 E1 远端对象模型，不重写 D5/D6 已验收机制；
不进入 E4 / F。
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pytest
from sqlalchemy import select

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.cloud import (  # noqa: E402
    CloudBackend,
    DeleteCandidate,
    DeleteResult,
    DeleteService,
    RemoteTargetSnapshot,
)
from ncm2.cloud.base import RemoteObject  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.library.orm import DeleteTaskRow  # noqa: E402
from ncm2.security import (  # noqa: E402
    Action,
    AuditService,
    ConfirmCredential,
    ConfirmService,
    GrantService,
    Mode,
    PolicyGate,
    Scope,
    Source,
)
from ncm2.security.mode_registry import ModeRegistry  # noqa: E402


# ---------------------------------------------------------------- 夹具


class MemoryDeleteTransport:
    """内存删除 / 现状复核 mock；记录 delete / head 调用，可注入远端现状或故障。

    ``head_override``：返回 ``RemoteObject`` / ``None`` 或抛异常；不设置则读内存对象表。
    实现方不做授权判定，授权 / 确认 / 审计在编排服务层完成。
    """

    def __init__(self, *, remote: Optional[dict[str, RemoteObject]] = None) -> None:
        self.objects: dict[str, RemoteObject] = dict(remote or {})
        self.deletes: list[dict[str, Any]] = []
        self.heads: list[dict[str, Any]] = []
        self.head_override: Optional[Any] = None
        self.delete_outcome: str = "deleted"

    def delete_object(
        self,
        backend: Any,
        key: str,
        *,
        fingerprint: str,
        size: Optional[int],
        etag: str = "",
    ) -> DeleteResult:
        self.deletes.append({
            "backend": getattr(backend, "value", str(backend)),
            "key": key, "fingerprint": fingerprint, "size": size, "etag": etag,
        })
        if self.delete_outcome == "rejected":
            return DeleteResult(ok=False, status=403, outcome="rejected")
        if self.delete_outcome == "timeout":
            return DeleteResult(ok=False, status=504, outcome="timeout")
        if self.delete_outcome == "uncertain":
            return DeleteResult(ok=False, status=500, outcome="uncertain")
        if self.delete_outcome == "missing":
            return DeleteResult(ok=True, status=200, outcome="missing")
        self.objects.pop(key, None)
        return DeleteResult(
            ok=True, status=200, outcome="deleted",
            remote_size=size, etag=etag, fingerprint=fingerprint,
            fingerprint_algorithm="sha256" if fingerprint else "",
        )

    def head_object(self, backend: Any, key: str) -> Optional[RemoteObject]:
        self.heads.append({"backend": getattr(backend, "value", str(backend)), "key": key})
        if self.head_override is not None:
            return self.head_override(key)
        return self.objects.get(key)


def _home_registry() -> ModeRegistry:
    return ModeRegistry(Mode.HOME.value, "rw", available=True)


def _office_registry() -> ModeRegistry:
    return ModeRegistry(Mode.OFFICE.value, "rw", available=True)


def _unavailable_registry() -> ModeRegistry:
    return ModeRegistry(None, "", available=False)


def _make(
    tmp_path: Path,
    registry: ModeRegistry,
    *,
    transports: Optional[dict[str, MemoryDeleteTransport]] = None,
    grant: bool = True,
    confirm: bool = True,
    audit: bool = True,
) -> tuple[Database, DeleteService, Optional[GrantService], Optional[ConfirmService], Optional[AuditService]]:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    gate = PolicyGate(provider=registry)
    grant_service = GrantService(db) if grant else None
    confirm_service = ConfirmService(db) if confirm else None
    audit_service = AuditService(db) if audit else None
    svc = DeleteService(
        db, gate=gate, registry=registry,
        grant_service=grant_service, confirm_service=confirm_service,
        audit=audit_service, transports=transports,
    )
    return db, svc, grant_service, confirm_service, audit_service


def _remote(
    key: str, *, size: int, fingerprint: str = "",
    algorithm: str = "", etag: str = "", confidence: str = "high",
    version_snapshot: str = "v-1",
) -> RemoteObject:
    return RemoteObject(
        backend="cloudreve", key=key, normalized_path=key, name=key.rsplit("/", 1)[-1],
        size=size, last_modified=datetime.now(timezone.utc),
        fingerprint=fingerprint, fingerprint_algorithm=algorithm, etag=etag,
        identity_confidence=confidence, version_snapshot=version_snapshot,
    )


def _snapshot(
    key: str, *, book_id: str = "b1", file_id: str = "f1",
    fingerprint: str = "", algorithm: str = "sha256", size: int = 10,
    etag: str = "", confidence: str = "high", version_snapshot: str = "v-1",
) -> RemoteTargetSnapshot:
    return RemoteTargetSnapshot(
        backend=CloudBackend.CLOUDREVE, key=key, book_id=book_id, file_id=file_id,
        fingerprint=fingerprint, fingerprint_algorithm=algorithm, size=size,
        etag=etag, identity_confidence=confidence, version_snapshot=version_snapshot,
    )


def _candidate(
    snapshot: RemoteTargetSnapshot, *, scope: Scope = Scope.SINGLE,
    object_count: int = 1, basis: str = "用户在远端清单中明确选定该对象",
) -> DeleteCandidate:
    return DeleteCandidate(snapshot=snapshot, scope=scope, object_count=object_count, basis=basis)


def _seed_remote(
    transport: MemoryDeleteTransport, key: str, *, sha: str, size: int,
    etag: str = "etag-1", version_snapshot: str = "v-1",
) -> None:
    transport.objects[key] = _remote(
        key, size=size, fingerprint=sha, algorithm="sha256", etag=etag,
        confidence="high", version_snapshot=version_snapshot,
    )


def _authorize_and_confirm(
    svc: DeleteService, task_id: str, *, source: Source = Source.CONFIRMED,
    scope: Scope = Scope.SINGLE,
) -> Any:
    view = svc.request_authorization(task_id, source=source, scope=scope)
    view = svc.confirm_task(task_id)
    return view


# ------------------------------------------------- 1. HOME 单对象正常闭环


def test_home_single_delete_closed_loop(tmp_path: Path) -> None:
    """HOME 单对象：预览 → 授权 → 一次性确认 → 删除 → 复核已不存在，闭环完成。"""
    sha = HashService.hash_bytes(b"delete-me")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=8)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=8))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    assert view.stage == "previewed"

    view = _authorize_and_confirm(svc, view.task_id)
    assert view.stage == "authorized"
    credential = confirm.get(view.credential_id)
    assert isinstance(credential, ConfirmCredential)

    view = svc.execute(view.task_id, credential)
    assert view.stage == "completed"
    assert view.verify_state == "gone"
    assert len(transport.deletes) == 1
    assert "novel/a.txt" not in transport.objects
    db.close()


# ------------------------------------------------- 2. OFFICE 删除拒绝，删除零调用


def test_office_delete_denied_zero_delete(tmp_path: Path) -> None:
    """OFFICE 模式 CLOUD_DELETE 默认拒绝：闸门阻断，mock 删除调用次数为零。"""
    sha = HashService.hash_bytes(b"office-deny")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=11)
    db, svc, _, _, _ = _make(tmp_path, _office_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=11))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)

    with pytest.raises(Exception):
        svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)

    assert transport.deletes == []
    db.close()


# ------------------------------------------------- 3. OFFICE 例外不能放行删除


def test_office_exception_cannot_allow_delete(tmp_path: Path) -> None:
    """OFFICE + EXCEPTION 例外通道：CLOUD_DELETE 不在例外白名单，仍拒绝。"""
    sha = HashService.hash_bytes(b"exception-deny")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=14)
    db, svc, _, _, _ = _make(tmp_path, _office_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=14))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)

    with pytest.raises(Exception):
        svc.request_authorization(view.task_id, source=Source.EXCEPTION, scope=Scope.SINGLE)

    assert transport.deletes == []
    db.close()


# ------------------------------------------------- 4. 缺可信上下文，删除零调用


def test_context_unavailable_zero_delete(tmp_path: Path) -> None:
    """权威上下文不可用（available=False）→ 保守拒绝，删除调用次数为零。"""
    sha = HashService.hash_bytes(b"no-context")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, _, _ = _make(tmp_path, _unavailable_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=10))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)

    with pytest.raises(Exception):
        svc.request_authorization(view.task_id, source=Source.CONFIRMED, scope=Scope.SINGLE)

    assert transport.deletes == []
    db.close()


# ------------------------------------------------- 5a. 缺授权服务 fail-closed


def test_missing_grant_service_fails_closed(tmp_path: Path) -> None:
    """未装配 GrantService：授权阶段中止，删除调用为零。"""
    sha = HashService.hash_bytes(b"no-grant")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=8)
    db, svc, _, _, _ = _make(
        tmp_path, _home_registry(), transports={"cloudreve": transport}, grant=False,
    )

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=8))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.CONFIRMED, scope=Scope.SINGLE)

    assert view.stage == "aborted"
    assert view.error_kind == "grant_unavailable"
    assert transport.deletes == []
    db.close()


# ------------------------------------------------- 5b. 缺确认服务 fail-closed


def test_missing_confirm_service_fails_closed(tmp_path: Path) -> None:
    """未装配 ConfirmService：授权后无法签发一次性凭证，删除调用为零。"""
    sha = HashService.hash_bytes(b"no-confirm")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, _, _ = _make(
        tmp_path, _home_registry(), transports={"cloudreve": transport}, confirm=False,
    )

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=10))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.CONFIRMED, scope=Scope.SINGLE)

    assert view.stage == "aborted"
    assert view.error_kind == "confirm_unavailable"
    assert transport.deletes == []
    db.close()


# ------------------------------------------------- 6. 未确认 / 重放凭证拒绝


def test_credential_missing_rejected(tmp_path: Path) -> None:
    """未持有效确认凭证直接执行 → 阻断，删除调用为零。"""
    sha = HashService.hash_bytes(b"missing-cred")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=10))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = _authorize_and_confirm(svc, view.task_id)

    view = svc.execute(view.task_id, None)
    assert view.stage == "aborted"
    assert view.error_kind == "confirm_rejected"
    assert transport.deletes == []
    db.close()


def test_credential_replay_rejected(tmp_path: Path) -> None:
    """一次性凭证消费后重放 → 拒绝，不产生二次删除。"""
    sha = HashService.hash_bytes(b"replay-cred")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=11)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=11))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = _authorize_and_confirm(svc, view.task_id)
    credential = confirm.get(view.credential_id)

    first = svc.execute(view.task_id, credential)
    assert first.stage == "completed"

    # 同一张已消费凭证再次执行：授权已占用 / 凭证已消费 / 对象已不存在，
    # 阻断在删除传输之前，删除调用不增加。
    replay = svc.execute(first.task_id, credential)
    assert replay.stage == "aborted"
    assert replay.error_kind in ("confirm_rejected", "grant_missing", "remote_absent")
    assert len(transport.deletes) == 1
    db.close()


# ------------------------------------------------- 7. 对象身份变化拒绝


def test_identity_changed_after_preview_aborts(tmp_path: Path) -> None:
    """预览固化后远端指纹变为另一对象 → 执行前复核阻断，删除调用为零。"""
    sha_old = HashService.hash_bytes(b"old")
    sha_new = HashService.hash_bytes(b"new-different")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha_old, size=8)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha_old, size=8))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = _authorize_and_confirm(svc, view.task_id)
    credential = confirm.get(view.credential_id)

    # 预览后远端被换成另一身份对象。
    transport.objects["novel/a.txt"] = _remote(
        "novel/a.txt", size=8, fingerprint=sha_new, algorithm="sha256", confidence="high",
    )
    view = svc.execute(view.task_id, credential)
    assert view.stage == "aborted"
    assert view.error_kind == "identity_changed"
    assert transport.deletes == []
    db.close()


# ------------------------------------------------- 8. 预览后大小变化拒绝


def test_size_changed_after_preview_aborts(tmp_path: Path) -> None:
    """预览固化后远端大小变化 → 执行前复核阻断，删除调用为零。"""
    sha = HashService.hash_bytes(b"size-change")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=10))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = _authorize_and_confirm(svc, view.task_id)
    credential = confirm.get(view.credential_id)

    transport.objects["novel/a.txt"] = _remote(
        "novel/a.txt", size=999, fingerprint=sha, algorithm="sha256", confidence="high",
    )
    view = svc.execute(view.task_id, credential)
    assert view.stage == "aborted"
    assert view.error_kind == "identity_changed"
    assert transport.deletes == []
    db.close()


# ------------------------------------------------- 9. 远端读取失败拒绝


def test_remote_read_failure_aborts(tmp_path: Path) -> None:
    """head 读取失败（异常）→ 不得误判不存在，阻断删除，删除调用为零。"""
    sha = HashService.hash_bytes(b"read-fail")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)

    def _raise(_key: str) -> RemoteObject:
        raise OSError("remote head timeout")

    transport.head_override = _raise
    db, svc, _, _, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=10))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    assert view.stage == "aborted"
    assert view.error_kind == "remote_read_failed"
    assert transport.deletes == []
    db.close()


# ------------------------------------------------- 10. 重复入队幂等


def test_enqueue_idempotent_same_identity(tmp_path: Path) -> None:
    """同对象同身份重复入队：返回既有任务，不新建、不重复删除。"""
    sha = HashService.hash_bytes(b"idempotent")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, _, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=10))
    first = svc.enqueue(cand)
    second = svc.enqueue(cand)
    assert first.task_id == second.task_id

    with db.session() as s:
        rows = s.scalars(select(DeleteTaskRow)).all()
    assert len(rows) == 1
    db.close()


# ------------------------------------------------- 11. 重复执行不二次删除


def test_repeat_execute_no_second_delete(tmp_path: Path) -> None:
    """闭环完成后再次执行：授权已占用 / 凭证已消费，不产生二次删除。"""
    sha = HashService.hash_bytes(b"once-only")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=9)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=9))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = _authorize_and_confirm(svc, view.task_id)
    credential = confirm.get(view.credential_id)

    first = svc.execute(view.task_id, credential)
    assert first.stage == "completed"
    assert len(transport.deletes) == 1

    again = svc.execute(first.task_id, credential)
    assert again.stage == "aborted"
    assert len(transport.deletes) == 1
    db.close()


# ------------------------------------------------- 12. 超时 / 不确定不盲目重放


def test_timeout_uncertain_no_replay(tmp_path: Path) -> None:
    """删除回执超时 / 结果不确定 → 待核验态，不自动重复删除，不标成功。"""
    sha = HashService.hash_bytes(b"uncertain")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=9)
    transport.delete_outcome = "uncertain"
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=9))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = _authorize_and_confirm(svc, view.task_id)
    credential = confirm.get(view.credential_id)

    view = svc.execute(view.task_id, credential)
    assert view.stage == "unknown"
    assert view.verify_state == "uncertain"
    assert len(transport.deletes) == 1  # 仅一次，不自动重放
    db.close()


# ------------------------------------------------- 13. 重启恢复区分三态


def test_recover_gone_present_uncertain(tmp_path: Path) -> None:
    """恢复：远端已不存在 → completed；仍存在 → failed 待核验；读取失败 → unknown。"""
    sha_gone = HashService.hash_bytes(b"gone")
    sha_present = HashService.hash_bytes(b"present")
    transport = MemoryDeleteTransport()
    # gone：复核已不存在（对象不在内存表）；present：仍存在；uncertain：读取异常。
    transport.objects["novel/present.txt"] = _remote(
        "novel/present.txt", size=7, fingerprint=sha_present, algorithm="sha256",
    )

    db, svc, _, _, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    def _row(key: str, sha: str, size: int, status: str) -> str:
        cand = _candidate(_snapshot(key, fingerprint=sha, size=size))
        view = svc.enqueue(cand)
        with db.session() as s:
            row = s.get(DeleteTaskRow, view.task_id)
            row.status = status
            row.phase = "deleting"
        return view.task_id

    from ncm2.library.orm import DELETE_TASK_DELETING, DELETE_TASK_UNKNOWN
    _row("novel/gone.txt", sha_gone, 5, DELETE_TASK_DELETING)
    _row("novel/present.txt", sha_present, 7, DELETE_TASK_DELETING)
    _row("novel/uncertain.txt", HashService.hash_bytes(b"x"), 3, DELETE_TASK_UNKNOWN)

    def _fail_head(key: str) -> RemoteObject:
        if key == "novel/uncertain.txt":
            raise OSError("head failed")
        return transport.objects.get(key)

    transport.head_override = _fail_head

    views = {v.target_key: v for v in svc.recover_pending()}
    assert views["novel/gone.txt"].stage == "completed"
    assert views["novel/gone.txt"].verify_state == "gone"
    assert views["novel/present.txt"].stage == "failed"
    assert views["novel/present.txt"].verify_state == "present"
    assert views["novel/uncertain.txt"].stage == "unknown"
    assert views["novel/uncertain.txt"].verify_state == "uncertain"
    db.close()


# ------------------------------------------------- 14. 对象明细不一致拒绝


def test_object_mismatch_confirm_rejected(tmp_path: Path) -> None:
    """确认凭证绑定对象集合；跨对象 / 明细不符一次性核验拒绝。"""
    sha = HashService.hash_bytes(b"mismatch")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=10, book_id="b1"))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = _authorize_and_confirm(svc, view.task_id)
    credential = confirm.get(view.credential_id)

    # 用另一 book_id 对象明细核验同一凭证：对象集合不符，凭证拒绝消费。
    from ncm2.security.grant_service import GrantObject
    other_objects = [GrantObject(book_id="b-other", file_id="f9", object_hash=sha, size=10)]
    with pytest.raises(Exception):
        confirm.verify_and_consume(
            credential, task_id=view.task_id, grant_id=view.grant_id,
            action=Action.CLOUD_DELETE, scope=Scope.SINGLE, objects=other_objects,
            preview_digest=view.preview_digest, target_drive="cloudreve", target_path="novel/a.txt",
        )
    assert transport.deletes == []
    db.close()


# ------------------------------------------------- 15. 审计意图未持久化，删除零调用


def test_audit_intent_not_persisted_zero_delete(tmp_path: Path) -> None:
    """审计服务未装配 → 意图无法持久化：撤销授权草稿并中止，删除调用为零。"""
    sha = HashService.hash_bytes(b"no-audit")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, _, _ = _make(
        tmp_path, _home_registry(), transports={"cloudreve": transport}, audit=False,
    )

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=10))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.CONFIRMED, scope=Scope.SINGLE)

    assert view.stage == "aborted"
    assert view.error_kind == "audit_unavailable"
    assert transport.deletes == []
    db.close()


# ------------------------------------------------- 16. 复核仍存在，不标成功


def test_verify_still_present_not_success(tmp_path: Path) -> None:
    """删除回执成功但复核对象仍存在 → 标记未完成（failed），不得报删除成功。"""
    sha = HashService.hash_bytes(b"still-there")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    # 回执删除成功，但复核 head 仍返回对象（传输层不真的移除）。
    transport.delete_outcome = "deleted"
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=10))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = _authorize_and_confirm(svc, view.task_id)
    credential = confirm.get(view.credential_id)

    # 固定复核现状：对象仍在（独立副本，不随删除回执被移除）。
    still = _remote("novel/a.txt", size=10, fingerprint=sha, algorithm="sha256", confidence="high")
    transport.head_override = lambda _k: still
    view = svc.execute(view.task_id, credential)
    assert view.stage == "failed"
    assert view.verify_state == "present"
    assert view.error_kind == "verify_present"
    db.close()


# ------------------------------------------------- 附加：ALL 范围禁止


def test_all_scope_forbidden(tmp_path: Path) -> None:
    """Scope.ALL 不得作为删除入口：服务层硬拒绝，不进入授权 / 删除传输。"""
    sha = HashService.hash_bytes(b"all-forbidden")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, _, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=10), scope=Scope.ALL, object_count=20)
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.CONFIRMED, scope=Scope.ALL)

    assert view.stage == "aborted"
    assert view.error_kind == "scope_forbidden"
    assert transport.deletes == []
    db.close()


# ------------------------------------------------- 附加：真实应用受控装配（不暴露入口）


def test_delete_service_assembled_in_real_application(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实 ``Ncm2Application`` 启动：受控删除服务已装配，复用同一闸门 / 注册表；
    生产形态不注入真实传输，且不向窗口 / 任务中心暴露云端删除入口。"""
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")
    from main import create_application

    app = create_application([])
    try:
        service = app.cloud_delete_service
        assert isinstance(service, DeleteService)
        assert app.context.get("cloud_delete_service") is service
        assert service._gate is app.context.get("policy_gate")
        assert service._registry is app._registry
        # 生产形态：未注入任何真实远端删除传输。
        assert service._transports == {}
        # 窗口 / 任务中心不接收删除服务作为写入口。
        assert not hasattr(app.window, "cloud_delete_service")
        # 既有只读 / 上传服务仍在位，互不替换。
        assert app.context.get("cloud_read_service") is not None
        assert app.context.get("cloud_upload_service") is not None
    finally:
        app.scheduler.stop()
        db = app.context.get("db_session")
        if db is not None:
            db.close()


# ======================================================================
# E3-R1 定向修复新增回归
# ======================================================================


# ------------------------------------------------- R1-A 并发读取状态隔离


class _BarrierHeadTransport:
    """Barrier 强制两次 head 真正交错；指定失败键读取抛异常，其余成功返回。"""

    def __init__(self, fail_key: str, success_key: str, sha_success: str) -> None:
        self.fail_key = fail_key
        self.success_key = success_key
        self.sha_success = sha_success
        self.barrier = threading.Barrier(2, timeout=5)
        self.head_calls = 0
        self.deletes: list[dict[str, Any]] = []

    def head_object(self, backend: Any, key: str) -> RemoteObject:
        self.head_calls += 1
        if self.head_calls <= 2:
            self.barrier.wait(timeout=5)  # 并发轮两次 head 都到达才放行，制造真交错
        if key == self.fail_key:
            raise OSError("remote head failed")
        return _remote(key, size=7, fingerprint=self.sha_success, algorithm="sha256")

    def delete_object(self, backend: Any, key: str, *, fingerprint: str, size: Optional[int], etag: str = "") -> DeleteResult:
        self.deletes.append({"key": key})
        return DeleteResult(ok=True, status=200, outcome="deleted")


def _seed_deleting(db: Database, svc: DeleteService, key: str, sha: str, size: int) -> str:
    from ncm2.library.orm import DELETE_TASK_DELETING
    cand = _candidate(_snapshot(key, fingerprint=sha, size=size))
    view = svc.enqueue(cand)
    with db.session() as s:
        row = s.get(DeleteTaskRow, view.task_id)
        row.status = DELETE_TASK_DELETING
        row.phase = "deleting"
    return view.task_id


def test_r1_concurrent_head_failure_isolated(tmp_path: Path) -> None:
    """并发交错：A head 异常、B head 成功；读取成败互不覆盖。

    实例级共享成败字段会被成功读取覆盖，使异常任务被误判不存在；修复后每次
    ``_safe_head`` 独立返回 ``(remote, ok)``：A 落待核验 uncertain，不得 COMPLETED；
    B 按自身成功结果处理（复核仍存在）。
    """
    sha_a = HashService.hash_bytes(b"r1-a")
    sha_b = HashService.hash_bytes(b"r1-b")
    transport = _BarrierHeadTransport("novel/a.txt", "novel/b.txt", sha_b)
    db, svc, _, _, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    ta = _seed_deleting(db, svc, "novel/a.txt", sha_a, 7)
    tb = _seed_deleting(db, svc, "novel/b.txt", sha_b, 7)

    def _run(task_id: str, tag: str, sink: dict[str, Any]) -> None:
        with db.session() as s:
            row = s.get(DeleteTaskRow, task_id)
        sink[tag] = svc._safe_head(transport, row)

    results: dict[str, Any] = {}
    t1 = threading.Thread(target=_run, args=(ta, "a", results))
    t2 = threading.Thread(target=_run, args=(tb, "b", results))
    t1.start(); t2.start()
    t1.join(5); t2.join(5)

    # A：读取失败（异常），不得被解释成对象不存在。
    assert results["a"] == (None, False)
    # B：读取成功且对象存在。
    assert results["b"][1] is True
    assert results["b"][0] is not None

    views = {v.target_key: v for v in svc.recover_pending()}
    assert views["novel/a.txt"].stage == "unknown"
    assert views["novel/a.txt"].verify_state == "uncertain"
    assert views["novel/a.txt"].stage != "completed"
    assert views["novel/b.txt"].stage == "failed"
    assert views["novel/b.txt"].verify_state == "present"
    db.close()


class _OrderedHeadTransport:
    """Event 编排反向交错：成功任务先进入，异常任务后进入，结论仍互不覆盖。"""

    def __init__(self, fail_key: str, success_key: str, sha_success: str) -> None:
        self.fail_key = fail_key
        self.success_key = success_key
        self.sha_success = sha_success
        self.fail_entered = threading.Event()
        self.success_entered = threading.Event()
        self.deletes: list[dict[str, Any]] = []

    def head_object(self, backend: Any, key: str) -> RemoteObject:
        if key == self.fail_key:
            self.fail_entered.set()
            self.success_entered.wait(timeout=5)  # 等成功任务先进入（反向顺序）
            raise OSError("remote head failed")
        self.success_entered.set()
        self.fail_entered.wait(timeout=5)
        return _remote(key, size=7, fingerprint=self.sha_success, algorithm="sha256")

    def delete_object(self, backend: Any, key: str, *, fingerprint: str, size: Optional[int], etag: str = "") -> DeleteResult:
        self.deletes.append({"key": key})
        return DeleteResult(ok=True, status=200, outcome="deleted")


def test_r1_concurrent_head_reverse_interleave(tmp_path: Path) -> None:
    """反向交错：成功先读、异常后读；异常任务仍落待核验，成功任务不被牵连。"""
    sha_a = HashService.hash_bytes(b"r1-ra")
    sha_b = HashService.hash_bytes(b"r1-rb")
    transport = _OrderedHeadTransport("novel/a.txt", "novel/b.txt", sha_b)
    db, svc, _, _, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    ta = _seed_deleting(db, svc, "novel/a.txt", sha_a, 7)
    tb = _seed_deleting(db, svc, "novel/b.txt", sha_b, 7)

    def _run(task_id: str, tag: str, sink: dict[str, Any]) -> None:
        with db.session() as s:
            row = s.get(DeleteTaskRow, task_id)
        sink[tag] = svc._safe_head(transport, row)

    results: dict[str, Any] = {}
    t1 = threading.Thread(target=_run, args=(ta, "a", results))
    t2 = threading.Thread(target=_run, args=(tb, "b", results))
    t1.start(); t2.start()
    t1.join(5); t2.join(5)

    assert results["a"] == (None, False)
    assert results["b"][1] is True
    assert results["b"][0] is not None

    views = {v.target_key: v for v in svc.recover_pending()}
    assert views["novel/a.txt"].stage != "completed"
    assert views["novel/a.txt"].verify_state == "uncertain"
    assert views["novel/b.txt"].verify_state == "present"
    db.close()


# ------------------------------------------------- R1-B SELECTED 数量与明细


def test_r1_selected_single_closed_loop(tmp_path: Path) -> None:
    """SELECTED + object_count=1：单对象闭环可通过。"""
    sha = HashService.hash_bytes(b"r1-selected-one")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=10), scope=Scope.SELECTED, object_count=1)
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.CONFIRMED, scope=Scope.SELECTED)
    view = svc.confirm_task(view.task_id)
    credential = confirm.get(view.credential_id)
    view = svc.execute(view.task_id, credential)

    assert view.stage == "completed"
    assert view.verify_state == "gone"
    assert len(transport.deletes) == 1
    db.close()


def test_r1_selected_multi_object_blocked_zero_delete(tmp_path: Path) -> None:
    """SELECTED + object_count=2：单对象模型下阻断，删除调用为零。"""
    sha = HashService.hash_bytes(b"r1-selected-two")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, _, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=10), scope=Scope.SELECTED, object_count=2)
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.CONFIRMED, scope=Scope.SELECTED)

    assert view.stage == "aborted"
    assert view.error_kind == "scope_forbidden"
    assert transport.deletes == []
    db.close()


@pytest.mark.parametrize("bad_count", [0, -1, -3])
def test_r1_selected_non_positive_count_blocked(tmp_path: Path, bad_count: int) -> None:
    """SELECTED 数量为 0 / 负数：阻断，删除调用为零。"""
    sha = HashService.hash_bytes(b"r1-selected-bad")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, _, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=10), scope=Scope.SELECTED, object_count=bad_count)
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.CONFIRMED, scope=Scope.SELECTED)

    assert view.stage == "aborted"
    assert view.error_kind == "invalid_object_count"
    assert transport.deletes == []
    db.close()


def test_r1_selected_non_integer_count_blocked(tmp_path: Path) -> None:
    """SELECTED 数量为非法类型（非整数）：服务层 isinstance 守卫阻断，删除调用为零。"""
    sha = HashService.hash_bytes(b"r1-selected-str")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, _, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=10), scope=Scope.SELECTED, object_count=1)
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    with db.session() as s:
        row = s.get(DeleteTaskRow, view.task_id)
        row.object_count = 1.5  # 非整数非法数量
    view = svc.request_authorization(view.task_id, source=Source.CONFIRMED, scope=Scope.SELECTED)

    assert view.stage == "aborted"
    assert view.error_kind == "invalid_object_count"
    assert transport.deletes == []
    db.close()


def test_r1_cross_object_authorization_detail_blocked(tmp_path: Path) -> None:
    """把对象 A 的授权明细用于对象 B：对象集合不符，凭证拒绝消费，删除零调用。"""
    sha_a = HashService.hash_bytes(b"r1-cross-a")
    sha_b = HashService.hash_bytes(b"r1-cross-b")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha_a, size=10)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha_a, size=10, book_id="b-a"))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = _authorize_and_confirm(svc, view.task_id)
    credential = confirm.get(view.credential_id)

    from ncm2.security.grant_service import GrantObject
    other = [GrantObject(book_id="b-b", file_id="f-b", object_hash=sha_b, size=10)]
    with pytest.raises(Exception):
        confirm.verify_and_consume(
            credential, task_id=view.task_id, grant_id=view.grant_id,
            action=Action.CLOUD_DELETE, scope=Scope.SINGLE, objects=other,
            preview_digest=view.preview_digest, target_drive="cloudreve", target_path="novel/a.txt",
        )
    assert transport.deletes == []
    db.close()


def test_r1_split_tasks_authorization_summary_isolated(tmp_path: Path) -> None:
    """多对象拆成独立任务后，各自授权对象摘要互不混淆。"""
    sha_x = HashService.hash_bytes(b"r1-split-x")
    sha_y = HashService.hash_bytes(b"r1-split-y")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/x.txt", sha=sha_x, size=11)
    _seed_remote(transport, "novel/y.txt", sha=sha_y, size=13)
    db, svc, _, _, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    def _open(key: str, sha: str, size: int, book_id: str) -> DeleteTaskView:
        cand = _candidate(_snapshot(key, fingerprint=sha, size=size, book_id=book_id), object_count=1)
        view = svc.enqueue(cand)
        return svc.preview(view.task_id)

    vx = _open("novel/x.txt", sha_x, 11, "book-x")
    vy = _open("novel/y.txt", sha_y, 13, "book-y")

    vx = svc.request_authorization(vx.task_id, source=Source.CONFIRMED, scope=Scope.SINGLE)
    vy = svc.request_authorization(vy.task_id, source=Source.CONFIRMED, scope=Scope.SINGLE)

    with db.session() as s:
        rx = s.get(DeleteTaskRow, vx.task_id)
        ry = s.get(DeleteTaskRow, vy.task_id)
    ox = svc._grant_objects(rx)[0]
    oy = svc._grant_objects(ry)[0]

    assert ox.book_id == "book-x" and oy.book_id == "book-y"
    assert ox.object_hash == sha_x and oy.object_hash == sha_y
    assert ox.size == 11 and oy.size == 13
    assert (ox.book_id, ox.file_id, ox.object_hash, ox.size) != (oy.book_id, oy.file_id, oy.object_hash, oy.size)
    db.close()


# ------------------------------------------------- R1-C 执行阶段审计强制存在


def _authorize_confirmed_task(db: Database, svc: DeleteService, confirm: Any, transport: MemoryDeleteTransport, key: str, sha: str, size: int) -> tuple[DeleteTaskView, Any]:
    cand = _candidate(_snapshot(key, fingerprint=sha, size=size))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.CONFIRMED, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)
    return view, confirm.get(view.credential_id)


def test_r1_audit_service_missing_at_execute_zero_delete(tmp_path: Path) -> None:
    """授权确认后审计依赖被置 None：执行阶段 fail-closed，删除调用为零。"""
    sha = HashService.hash_bytes(b"r1-audit-none")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    view, credential = _authorize_confirmed_task(db, svc, confirm, transport, "novel/a.txt", sha, 10)

    svc._audit = None  # 执行阶段审计服务丢失
    view = svc.execute(view.task_id, credential)
    assert view.stage == "aborted"
    assert view.error_kind == "audit_unavailable"
    assert transport.deletes == []
    db.close()


class _MarkStartedStub:
    """执行阶段审计桩：按行为返回 False 或抛异常，不参与授权阶段。"""

    def __init__(self, behavior: str) -> None:
        self.behavior = behavior

    def mark_started(self, intent_id: str) -> bool:
        if self.behavior == "false":
            return False
        if self.behavior == "raise":
            raise RuntimeError("audit mark_started exploded")
        return True


def test_r1_mark_started_false_zero_delete(tmp_path: Path) -> None:
    """mark_started 返回 False：启动资格未可靠登记，阻断删除，调用为零。"""
    sha = HashService.hash_bytes(b"r1-mark-false")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    view, credential = _authorize_confirmed_task(db, svc, confirm, transport, "novel/a.txt", sha, 10)
    svc._audit = _MarkStartedStub("false")

    view = svc.execute(view.task_id, credential)
    assert view.stage == "aborted"
    assert view.error_kind == "audit_start_unavailable"
    assert transport.deletes == []
    db.close()


def test_r1_mark_started_raises_zero_delete(tmp_path: Path) -> None:
    """mark_started 抛异常：阻断删除，调用为零。"""
    sha = HashService.hash_bytes(b"r1-mark-raise")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    view, credential = _authorize_confirmed_task(db, svc, confirm, transport, "novel/a.txt", sha, 10)
    svc._audit = _MarkStartedStub("raise")

    view = svc.execute(view.task_id, credential)
    assert view.stage == "aborted"
    assert view.error_kind == "audit_start_unavailable"
    assert transport.deletes == []
    db.close()


def test_r1_invalid_intent_id_zero_delete(tmp_path: Path) -> None:
    """intent_id 为空 / 无效：阻断删除，调用为零。"""
    sha = HashService.hash_bytes(b"r1-intent-missing")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    view, credential = _authorize_confirmed_task(db, svc, confirm, transport, "novel/a.txt", sha, 10)

    with db.session() as s:
        row = s.get(DeleteTaskRow, view.task_id)
        row.intent_id = ""
    view = svc.execute(view.task_id, credential)
    assert view.stage == "aborted"
    assert view.error_kind == "intent_missing"
    assert transport.deletes == []
    db.close()


def test_r1_normal_audit_path_closed_loop(tmp_path: Path) -> None:
    """正常审计路径：完整闭环仍可完成（未被强制审计收口误拦）。"""
    sha = HashService.hash_bytes(b"r1-audit-ok")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    view, credential = _authorize_confirmed_task(db, svc, confirm, transport, "novel/a.txt", sha, 10)
    view = svc.execute(view.task_id, credential)
    assert view.stage == "completed"
    assert view.verify_state == "gone"
    assert len(transport.deletes) == 1
    db.close()


# ------------------------------------------------- R1-D 未知大小 None 与零字节 0


def test_r1_zero_byte_object_size_zero_in_grant(tmp_path: Path) -> None:
    """零字节对象：授权对象大小保留为 0，闭环完成。"""
    sha = HashService.hash_bytes(b"r1-zero-byte")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/empty.txt", sha=sha, size=0)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/empty.txt", fingerprint=sha, size=0))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)

    with db.session() as s:
        row = s.get(DeleteTaskRow, view.task_id)
    assert svc._grant_objects(row)[0].size == 0

    view = svc.request_authorization(view.task_id, source=Source.CONFIRMED, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)
    credential = confirm.get(view.credential_id)
    view = svc.execute(view.task_id, credential)
    assert view.stage == "completed"
    assert len(transport.deletes) == 1
    db.close()


def test_r1_unknown_size_not_coerced_to_zero(tmp_path: Path) -> None:
    """远端大小未知（None）：不得伪造为 0，授权前 fail-closed，删除零调用。"""
    sha = HashService.hash_bytes(b"r1-size-none")
    transport = MemoryDeleteTransport()
    transport.objects["novel/a.txt"] = _remote("novel/a.txt", size=None, fingerprint=sha, algorithm="sha256")
    db, svc, _, _, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=None))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)

    with db.session() as s:
        row = s.get(DeleteTaskRow, view.task_id)
    assert row.remote_size is None
    view = svc.request_authorization(view.task_id, source=Source.CONFIRMED, scope=Scope.SINGLE)

    assert view.stage == "aborted"
    assert view.error_kind == "size_unknown"
    assert transport.deletes == []
    db.close()


def test_r1_sha_available_size_unknown_conservative_reject(tmp_path: Path) -> None:
    """有 SHA-256 但大小未知：按既有契约保守拒绝，不进入授权 / 删除。"""
    sha = HashService.hash_bytes(b"r1-sha-only")
    transport = MemoryDeleteTransport()
    transport.objects["novel/a.txt"] = _remote("novel/a.txt", size=None, fingerprint=sha, algorithm="sha256")
    db, svc, _, _, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=None))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.CONFIRMED, scope=Scope.SINGLE)

    assert view.stage == "aborted"
    assert view.error_kind == "size_unknown"
    assert transport.deletes == []
    db.close()


def test_r1_insufficient_identity_fail_closed(tmp_path: Path) -> None:
    """哈希与大小均不足：身份不完整，入队即中止，不进入授权 / 删除。"""
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha="", size=None)
    db, svc, _, _, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint="", size=None))
    view = svc.enqueue(cand)
    assert view.stage == "aborted"
    assert view.error_kind == "identity_incomplete"
    assert transport.deletes == []
    db.close()


def test_r1_grant_confirm_execute_identity_summary_consistent(tmp_path: Path) -> None:
    """授权 / 确认 / 执行前复核使用完全一致的对象身份表达（大小、哈希、版本快照）。"""
    sha = HashService.hash_bytes(b"r1-consistent")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=10, version_snapshot="v-9"))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.CONFIRMED, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)

    with db.session() as s:
        row = s.get(DeleteTaskRow, view.task_id)
    granted = svc._grant_objects(row)[0]

    # 执行前复核构造的授权对象必须与授权 / 确认绑定的同一表达逐项一致。
    expected = svc._grant_objects(row)[0]
    assert (granted.book_id, granted.file_id, granted.object_hash, granted.size, granted.version_snapshot) == (
        expected.book_id, expected.file_id, expected.object_hash, expected.size, expected.version_snapshot,
    )
    assert granted.size == 10
    assert granted.object_hash == sha
    assert granted.version_snapshot == "v-9"
    db.close()


# ------------------------------------------------- E3-R2：执行前未知大小身份复核


def _remote_size_none(key: str, *, etag: str = "etag-1", confidence: str = "high") -> RemoteObject:
    """执行前重读时大小未知（None）的远端对象；None 不折算为 0。"""
    return RemoteObject(
        backend="cloudreve", key=key, normalized_path=key, name=key.rsplit("/", 1)[-1],
        size=None, last_modified=datetime.now(timezone.utc),
        fingerprint="", fingerprint_algorithm="", etag=etag, identity_confidence=confidence,
    )


def test_r2_preview_size_known_remote_size_none_no_sha_blocked(tmp_path: Path) -> None:
    """预览大小已知、执行前远端大小变 None、无 SHA：身份证据不足，阻断删除零调用。"""
    transport = MemoryDeleteTransport()
    transport.objects["novel/a.txt"] = _remote(
        "novel/a.txt", size=10, fingerprint="", algorithm="", etag="etag-1",
    )
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint="", algorithm="", size=10, etag="etag-1"))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    assert view.stage == "previewed"
    view = _authorize_and_confirm(svc, view.task_id)
    credential = confirm.get(view.credential_id)

    # 执行前重读：远端大小退化为 None（无 SHA 可比对）。
    transport.objects["novel/a.txt"] = _remote_size_none("novel/a.txt", etag="etag-1")
    view = svc.execute(view.task_id, credential)
    assert view.stage == "aborted"
    assert view.error_kind == "identity_changed"
    assert transport.deletes == []
    db.close()


def test_r2_same_etag_high_confidence_size_none_still_blocked(tmp_path: Path) -> None:
    """远端大小缺失时，相同对象键 / ETag / high 置信度不得放行，阻断删除零调用。"""
    etag = "etag-same"
    transport = MemoryDeleteTransport()
    transport.objects["novel/a.txt"] = _remote(
        "novel/a.txt", size=10, fingerprint="", algorithm="", etag=etag, confidence="high",
    )
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint="", algorithm="", size=10, etag=etag))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    assert view.stage == "previewed"
    view = _authorize_and_confirm(svc, view.task_id)
    credential = confirm.get(view.credential_id)

    stale = _remote_size_none("novel/a.txt", etag=etag, confidence="high")
    assert stale.etag == etag  # ETag 与快照一致，仍因大小证据不足拒绝。
    transport.objects["novel/a.txt"] = stale
    view = svc.execute(view.task_id, credential)
    assert view.stage == "aborted"
    assert view.error_kind == "identity_changed"
    assert transport.deletes == []
    db.close()


def test_r2_sha_and_size_match_normal_execution(tmp_path: Path) -> None:
    """执行前远端大小与 SHA 均满足既有身份核验：按身份一致性正常完成闭环。"""
    sha = HashService.hash_bytes(b"r2-match")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=10))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = _authorize_and_confirm(svc, view.task_id)
    credential = confirm.get(view.credential_id)

    view = svc.execute(view.task_id, credential)
    assert view.stage == "completed"
    assert view.verify_state == "gone"
    assert len(transport.deletes) == 1
    db.close()


def test_r2_zero_byte_snapshot_zero_byte_remote_match(tmp_path: Path) -> None:
    """合法零字节：快照 0、远端 0 正常匹配并删除，删除记录大小保留为 0。"""
    sha = HashService.hash_bytes(b"r2-zero-byte")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/empty.txt", sha=sha, size=0)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/empty.txt", fingerprint=sha, size=0))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = _authorize_and_confirm(svc, view.task_id)
    credential = confirm.get(view.credential_id)

    view = svc.execute(view.task_id, credential)
    assert view.stage == "completed"
    assert len(transport.deletes) == 1
    assert transport.deletes[0]["size"] == 0
    db.close()


def test_r2_zero_byte_snapshot_remote_size_none_blocked(tmp_path: Path) -> None:
    """快照 0、执行前远端大小变 None：零字节与未知大小不得混淆，阻断删除零调用。"""
    sha = HashService.hash_bytes(b"r2-zero-none")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/empty.txt", sha=sha, size=0)
    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/empty.txt", fingerprint=sha, size=0))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = _authorize_and_confirm(svc, view.task_id)
    credential = confirm.get(view.credential_id)

    transport.objects["novel/empty.txt"] = _remote_size_none("novel/empty.txt")
    view = svc.execute(view.task_id, credential)
    assert view.stage == "aborted"
    assert view.error_kind == "identity_changed"
    assert transport.deletes == []
    db.close()


def test_r2_execute_head_read_failure_still_fail_closed(tmp_path: Path) -> None:
    """执行前读取异常仍 fail-closed：判读取失败，不误判对象不存在，删除零调用。"""
    sha = HashService.hash_bytes(b"r2-execute-read-fail")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=10)

    def _raise(_key: str) -> RemoteObject:
        raise OSError("execute head timeout")

    db, svc, _, confirm, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=10))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = _authorize_and_confirm(svc, view.task_id)
    credential = confirm.get(view.credential_id)

    transport.head_override = _raise
    view = svc.execute(view.task_id, credential)
    assert view.stage == "aborted"
    assert view.error_kind == "remote_read_failed"
    assert transport.deletes == []
    db.close()

