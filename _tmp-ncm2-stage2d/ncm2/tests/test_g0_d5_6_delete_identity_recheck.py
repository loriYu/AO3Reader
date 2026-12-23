"""G0 · D5-6 删除链执行前身份摘要核验定向测试（隔离 mock，真实编排路径）。

覆盖任务书必测场景（走 ``DeleteService.execute()`` 真实编排，核对传输调用次数、
授权状态、确认凭证状态、任务状态与审计结果）：

1. SHA-256 变化 → 拒绝，删除传输调用为零；
2. size 变化 → 拒绝，删除传输调用为零（既有 ``test_d7_e3_delete_service`` 覆盖，
   本文件不重复）；
3. 权威版本身份变化 → 拒绝，删除传输调用为零；
4. ETag 单独变化 → 不得仅因 ETag 刷新判定身份变化，既有闭环可完成；
5. 当前身份完全一致 → 正常走受控执行路径（既有闭环覆盖）；
6. 预览后无法重新取得权威版本身份 → fail-closed；
7. 旧 / 篡改摘要不得在新规则下被静默接受 → 要求重新预览、授权、确认。

口径：真实 ``DeleteService`` 编排 + 真实 ``GrantService`` / ``ConfirmService`` /
``AuditService`` / ``PolicyGate`` / ``ModeRegistry``；远端交互全部经注入内存 mock，
不连小蓝云盘 / 缤纷云 / 小蓝 S4，不用真实凭据，不碰正式资料。ETag 不冒充 SHA-256，
版本身份当前远端接口不可得时 fail-closed，不降级为只比 ETag / 路径。
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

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
from ncm2.library.orm import AuthGrantRow, ConfirmCredentialRow, DeleteTaskRow  # noqa: E402
from ncm2.security import (  # noqa: E402
    Action,
    AuditService,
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
    """内存删除 / 现状复核 mock；记录 delete / head 调用，可注入远端现状或故障。"""

    def __init__(self, *, remote: Optional[dict[str, RemoteObject]] = None) -> None:
        self.objects: dict[str, RemoteObject] = dict(remote or {})
        self.deletes: list[dict[str, Any]] = []
        self.head_override: Optional[Any] = None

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
        self.objects.pop(key, None)
        return DeleteResult(
            ok=True, status=200, outcome="deleted",
            remote_size=size, etag=etag, fingerprint=fingerprint,
            fingerprint_algorithm="sha256" if fingerprint else "",
        )

    def head_object(self, backend: Any, key: str) -> Optional[RemoteObject]:
        if self.head_override is not None:
            return self.head_override(key)
        return self.objects.get(key)


def _home_registry() -> ModeRegistry:
    return ModeRegistry(Mode.HOME.value, "rw", available=True)


def _make(
    tmp_path: Path,
    transport: MemoryDeleteTransport,
) -> tuple[Database, DeleteService, GrantService, ConfirmService, AuditService]:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    registry = _home_registry()
    gate = PolicyGate(provider=registry)
    grant_service = GrantService(db)
    confirm_service = ConfirmService(db)
    audit_service = AuditService(db)
    svc = DeleteService(
        db, gate=gate, registry=registry,
        grant_service=grant_service, confirm_service=confirm_service,
        audit=audit_service, transports={"cloudreve": transport},
    )
    return db, svc, grant_service, confirm_service, audit_service


def _remote(
    key: str, *, size: int, fingerprint: str = "", algorithm: str = "",
    etag: str = "", version_snapshot: str = "v1", confidence: str = "high",
) -> RemoteObject:
    return RemoteObject(
        backend="cloudreve", key=key, normalized_path=key,
        name=key.rsplit("/", 1)[-1],
        size=size, last_modified=datetime.now(timezone.utc),
        fingerprint=fingerprint, fingerprint_algorithm=algorithm, etag=etag,
        identity_confidence=confidence, version_snapshot=version_snapshot,
    )


def _snapshot(
    key: str, *, fingerprint: str, size: int, version_snapshot: str = "v1",
) -> RemoteTargetSnapshot:
    return RemoteTargetSnapshot(
        backend=CloudBackend.CLOUDREVE, key=key, book_id="b1", file_id="f1",
        fingerprint=fingerprint, fingerprint_algorithm="sha256", size=size,
        version_snapshot=version_snapshot,
    )


def _credential_still_issued(db: Database, credential_id: str) -> None:
    with db.session() as s:
        row = s.get(ConfirmCredentialRow, credential_id)
    assert row.status == "issued"
    assert row.uses_remaining == 1


def _open_authorize_confirm(
    svc: DeleteService, grant: GrantService, confirm: ConfirmService,
    key: str, snapshot: RemoteTargetSnapshot,
) -> tuple[str, Any, Any]:
    candidate = DeleteCandidate(snapshot=snapshot, scope=Scope.SINGLE, object_count=1,
                               basis="用户在远端清单中明确选定该对象")
    view = svc.enqueue(candidate)
    view = svc.preview(view.task_id)
    assert view.stage == "previewed"
    view = svc.request_authorization(view.task_id, source=Source.CONFIRMED, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)
    assert view.stage == "authorized"
    credential = confirm.get(view.credential_id)
    return view.task_id, view, credential


# ------------------------------------------------- 3. 权威版本身份变化拒绝


def test_version_identity_changed_after_preview_aborts(tmp_path: Path) -> None:
    """预览 / 授权 / 确认绑定版本 v1；执行前远端版本推进到 v2（指纹 / 大小不变）
    → 执行前复核阻断，删除传输调用为零，授权与凭证均未消费，无成功审计事件。"""
    sha = HashService.hash_bytes(b"ver-change")
    transport = MemoryDeleteTransport()
    transport.objects["novel/a.txt"] = _remote(
        "novel/a.txt", size=10, fingerprint=sha, algorithm="sha256",
        etag="e1", version_snapshot="v1",
    )
    db, svc, grant, confirm, audit = _make(tmp_path, transport)

    task_id, view, credential = _open_authorize_confirm(
        svc, grant, confirm, "novel/a.txt",
        _snapshot("novel/a.txt", fingerprint=sha, size=10, version_snapshot="v1"),
    )

    # 预览后远端版本推进到 v2，指纹 / 大小保持不变。
    transport.objects["novel/a.txt"] = _remote(
        "novel/a.txt", size=10, fingerprint=sha, algorithm="sha256",
        etag="e1", version_snapshot="v2",
    )

    view = svc.execute(task_id, credential)
    assert view.stage == "aborted"
    assert view.error_kind == "identity_changed"
    assert transport.deletes == []

    # 授权未被消费：仍 ISSUED、剩余 1 次；凭证未被一次性占用。
    record = grant.get(view.grant_id)
    assert record.status == "issued"
    assert record.uses_remaining == 1
    _credential_still_issued(db, view.credential_id)

    # 未产生成功审计事件；任务未进入删除 / 完成闭环。
    assert audit.list_events(task_id=task_id, event_type="EXEC_SUCCESS") == []
    db.close()


# ------------------------------------------------- 4. ETag 单独变化不误判


def test_etag_only_change_not_treated_as_identity_change(tmp_path: Path) -> None:
    """指纹 / 大小 / 版本一致，仅 ETag 刷新 → 身份不变，既有受控闭环可完成。"""
    sha = HashService.hash_bytes(b"etag-only")
    transport = MemoryDeleteTransport()
    transport.objects["novel/a.txt"] = _remote(
        "novel/a.txt", size=10, fingerprint=sha, algorithm="sha256", etag="e1",
    )
    db, svc, grant, confirm, _audit = _make(tmp_path, transport)

    task_id, view, credential = _open_authorize_confirm(
        svc, grant, confirm, "novel/a.txt",
        _snapshot("novel/a.txt", fingerprint=sha, size=10),
    )

    # 执行前仅 ETag 刷新，指纹 / 大小 / 版本均不变。
    transport.objects["novel/a.txt"] = _remote(
        "novel/a.txt", size=10, fingerprint=sha, algorithm="sha256", etag="e2",
    )

    view = svc.execute(task_id, credential)
    assert view.stage == "completed"
    assert view.verify_state == "gone"
    assert len(transport.deletes) == 1
    db.close()


# ------------------------------------------------- 6. 重读无法取得版本身份 fail-closed


def test_bound_version_unavailable_on_recheck_fail_closed(tmp_path: Path) -> None:
    """预览绑定版本 v1；执行前远端无法再提供版本身份（版本字段为空）→ 不得用旧值
    冒充当前版本，fail-closed，删除传输调用为零。"""
    sha = HashService.hash_bytes(b"version-gone")
    transport = MemoryDeleteTransport()
    transport.objects["novel/a.txt"] = _remote(
        "novel/a.txt", size=10, fingerprint=sha, algorithm="sha256",
        etag="e1", version_snapshot="v1",
    )
    db, svc, grant, confirm, audit = _make(tmp_path, transport)

    task_id, view, credential = _open_authorize_confirm(
        svc, grant, confirm, "novel/a.txt",
        _snapshot("novel/a.txt", fingerprint=sha, size=10, version_snapshot="v1"),
    )

    # 执行前远端版本身份缺失（空串），指纹 / 大小仍在。
    transport.objects["novel/a.txt"] = _remote(
        "novel/a.txt", size=10, fingerprint=sha, algorithm="sha256",
        etag="e1", version_snapshot="",
    )

    view = svc.execute(task_id, credential)
    assert view.stage == "aborted"
    assert view.error_kind == "identity_changed"
    assert transport.deletes == []

    record = grant.get(view.grant_id)
    assert record.status == "issued"
    assert record.uses_remaining == 1
    _credential_still_issued(db, view.credential_id)
    assert audit.list_events(task_id=task_id, event_type="EXEC_SUCCESS") == []
    db.close()


# ------------------------------------------------- 7. 旧 / 篡改摘要不被静默接受


def test_stale_preview_digest_not_silently_accepted(tmp_path: Path) -> None:
    """授权 / 确认绑定摘要被替换为旧规则 / 漂移摘要后，执行前以本次重读身份重算摘要
    核验不符 → 阻断，要求重新预览、授权、确认；删除传输调用为零。"""
    sha = HashService.hash_bytes(b"stale-digest")
    transport = MemoryDeleteTransport()
    transport.objects["novel/a.txt"] = _remote(
        "novel/a.txt", size=10, fingerprint=sha, algorithm="sha256", etag="e1",
    )
    db, svc, grant, confirm, audit = _make(tmp_path, transport)

    task_id, view, credential = _open_authorize_confirm(
        svc, grant, confirm, "novel/a.txt",
        _snapshot("novel/a.txt", fingerprint=sha, size=10),
    )

    # 模拟旧规则 / 漂移固化摘要：库内预览摘要被篡改。
    with db.session() as s:
        row = s.get(DeleteTaskRow, task_id)
        row.preview_digest = "stale-or-legacy-digest"

    view = svc.execute(task_id, credential)
    assert view.stage == "aborted"
    assert view.error_kind == "identity_drift"
    assert transport.deletes == []

    record = grant.get(view.grant_id)
    assert record.status == "issued"
    assert record.uses_remaining == 1
    _credential_still_issued(db, view.credential_id)
    assert audit.list_events(task_id=task_id, event_type="EXEC_SUCCESS") == []
    db.close()


# ------------------------------------------------- 8. 预览缺版本身份不可执行


def test_preview_missing_version_identity_not_executable(tmp_path: Path) -> None:
    """三元组必要字段缺失（版本身份为空）：不生成可执行删除预览，落不可执行中止态；
    空版本快照不是合法空身份，不进入授权 / 确认，删除传输调用为零。"""
    sha = HashService.hash_bytes(b"no-version")
    transport = MemoryDeleteTransport()
    transport.objects["novel/a.txt"] = _remote(
        "novel/a.txt", size=10, fingerprint=sha, algorithm="sha256",
        etag="e1", version_snapshot="",
    )
    db, svc, grant, confirm, audit = _make(tmp_path, transport)

    cand = DeleteCandidate(
        snapshot=_snapshot("novel/a.txt", fingerprint=sha, size=10, version_snapshot=""),
        scope=Scope.SINGLE, object_count=1, basis="用户在远端清单中明确选定该对象",
    )
    view = svc.enqueue(cand)
    # 入队身份完整性即判不完整；再次预览仍保持中止，不进入可执行态。
    assert view.stage == "aborted"
    assert view.error_kind == "identity_incomplete"
    view = svc.preview(view.task_id)
    assert view.stage == "aborted"
    assert transport.deletes == []

    # 未产生授权记录 / 确认凭证 / 成功审计。
    with db.session() as s:
        assert s.query(AuthGrantRow).count() == 0
    assert audit.list_events(event_type="EXEC_SUCCESS") == []
    db.close()


def test_preview_remote_version_gone_not_executable(tmp_path: Path) -> None:
    """入队快照带版本 v1；预览重读远端时版本身份已消失（空串）→ 预览不可执行，
    不进入授权 / 确认，删除传输调用为零。"""
    sha = HashService.hash_bytes(b"preview-version-gone")
    transport = MemoryDeleteTransport()
    transport.objects["novel/a.txt"] = _remote(
        "novel/a.txt", size=10, fingerprint=sha, algorithm="sha256",
        etag="e1", version_snapshot="",
    )
    db, svc, grant, confirm, audit = _make(tmp_path, transport)

    cand = DeleteCandidate(
        snapshot=_snapshot("novel/a.txt", fingerprint=sha, size=10, version_snapshot="v1"),
        scope=Scope.SINGLE, object_count=1, basis="用户在远端清单中明确选定该对象",
    )
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    assert view.stage == "aborted"
    assert view.error_kind == "identity_incomplete"
    assert transport.deletes == []
    with db.session() as s:
        assert s.query(AuthGrantRow).count() == 0
    assert audit.list_events(event_type="EXEC_SUCCESS") == []
    db.close()


# ------------------------------------------------- 9. 身份完全一致受控闭环


def test_full_identity_match_closed_loop(tmp_path: Path) -> None:
    """SHA-256 / size / 版本身份完全一致，ETag 不变 → 正常走既有受控执行闭环。"""
    sha = HashService.hash_bytes(b"full-match")
    transport = MemoryDeleteTransport()
    transport.objects["novel/a.txt"] = _remote(
        "novel/a.txt", size=10, fingerprint=sha, algorithm="sha256",
        etag="e1", version_snapshot="v1",
    )
    db, svc, grant, confirm, _audit = _make(tmp_path, transport)

    task_id, view, credential = _open_authorize_confirm(
        svc, grant, confirm, "novel/a.txt",
        _snapshot("novel/a.txt", fingerprint=sha, size=10, version_snapshot="v1"),
    )

    view = svc.execute(task_id, credential)
    assert view.stage == "completed"
    assert view.verify_state == "gone"
    assert len(transport.deletes) == 1
    db.close()
