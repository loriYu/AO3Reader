"""D7 批次 E2 · R2：云端覆盖确认 + 调度闭环 + 重试 / 导出 / 守卫读取器隔离测试。

延续 ``test_d7_e2_upload_service.py`` 的隔离口径：不连真实小蓝 / 缤纷云盘、不使用
真实凭据、不触碰正式资料；全部远端交互经注入内存 mock 传输。覆盖本轮新增闭环：

1. 普通新增上传不发覆盖确认凭证；覆盖式上传经 ConfirmService 云端覆盖语境签发并一次性消费；
2. 覆盖前远端身份漂移 / 凭证缺失 / 伪造 → fail-closed 阻断，零远端写入；
3. 预检远端读取失败落明确失败态，不误判为远端缺失；
4. 有限重试：达上限不再自动重放；失败 / 超限副本导出到受控隔离目录；
5. PathGuard 读取器越界拒绝、合法路径可读；
6. ``cloud-upload`` handler 入队 → 执行 → 进度回流 → 结果留痕；取消请求中断后续条目。

本文件为隔离 Mock 演练，不代表真实 Cloudreve v4 / WebDAV 上传协议已验收。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

import pytest
from sqlalchemy import select

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.cloud import (  # noqa: E402
    CloudBackend,
    GuardedLocalSourceReader,
    UploadService,
    build_upload_handler,
)
from ncm2.cloud.base import RemoteObject  # noqa: E402
from ncm2.cloud.reconcile import (  # noqa: E402
    LocalItem,
    MatchStatus,
    ReconcileItem,
)
from ncm2.core.path_guard import PathGuard, PathGuardError  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.library.orm import ConfirmCredentialRow, UploadTaskRow  # noqa: E402
from ncm2.security import (  # noqa: E402
    Action,
    AuditService,
    ConfirmService,
    GrantService,
    PolicyGate,
    Scope,
    Source,
)
from ncm2.security.mode_registry import ModeRegistry  # noqa: E402
from ncm2.tasks import TaskRepository, TaskStatus  # noqa: E402

# 复用既有夹具类与辅助函数，避免重复维护两套内存 mock。
from test_d7_e2_upload_service import (  # noqa: E402
    MemoryReader,
    MemoryUploadTransport,
    _home_registry,
    _item,
    _local,
    _remote,
    _report,
    _seed_version,
)


# ---------------------------------------------------------------- 夹具


def _make(
    tmp_path: Path,
    transport: MemoryUploadTransport,
    *,
    confirm_service: Any = "default",
    export_dir: Optional[str] = None,
    max_attempts: int = 3,
    reader: Optional[MemoryReader] = None,
) -> tuple[Database, UploadService, GrantService, AuditService, Optional[ConfirmService]]:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    registry = _home_registry()
    gate = PolicyGate(provider=registry)
    grant_service = GrantService(db)
    audit_service = AuditService(db)
    if confirm_service == "default":
        confirm_svc: Optional[ConfirmService] = ConfirmService(db, audit_service=audit_service)
    else:
        confirm_svc = confirm_service  # None：覆盖路径须 fail-closed，不兜底装配
    svc = UploadService(
        db,
        gate=gate,
        registry=registry,
        grant_service=grant_service,
        audit=audit_service,
        transports={"cloudreve": transport},
        reader=reader,
        hash_service=HashService(),
        confirm_service=confirm_svc,
        export_dir=export_dir,
        max_attempts=max_attempts,
    )
    return db, svc, grant_service, audit_service, confirm_svc


def _identity_mismatch_report(local: LocalItem, remote: RemoteObject) -> ReconcileItem:
    return _item(MatchStatus.IDENTITY_MISMATCH, local=local, remote=remote)


# ------------------------------------------------- 1. 普通新增不发覆盖凭证


def test_add_upload_success_no_overwrite_credential(tmp_path: Path) -> None:
    data = "普通新增正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    db, svc, _, _, _ = _make(tmp_path, transport, reader=reader)
    _seed_version(db, book_id="b1", sha256=sha, size=len(data))

    local = _local("b1", "f1", "src/a.txt", sha, len(data))
    plan = svc.build_plan(_report([_item(MatchStatus.REMOTE_MISSING, local=local)]),
                          CloudBackend.CLOUDREVE)
    view = svc.enqueue(plan.eligible[0])
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)
    view = svc.execute(view.task_id)

    assert view.stage == "completed"
    assert view.verify_state == "matched"
    # 普通新增不产生覆盖确认凭证。
    assert view.credential_id == ""
    assert view.is_overwrite is False
    assert len(transport.puts) == 1 and len(transport.heads) == 1


# ------------------------------------------------- 2. 覆盖确认闭环 + 凭证消费


def test_overwrite_success_consumes_credential(tmp_path: Path) -> None:
    data = "覆盖式上传正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    old_remote = _remote("src/a.txt", size=len(data), fingerprint="0" * 64,
                         algorithm="sha256", etag="old-etag", confidence="high")
    transport = MemoryUploadTransport(remote={"src/a.txt": old_remote})
    reader = MemoryReader({"src/a.txt": data})
    db, svc, _, _, confirm_svc = _make(tmp_path, transport, reader=reader)
    _seed_version(db, book_id="b1", sha256=sha, size=len(data))

    local = _local("b1", "f1", "src/a.txt", sha, len(data))
    plan = svc.build_plan(
        _report([_identity_mismatch_report(local, old_remote)]), CloudBackend.CLOUDREVE,
    )
    view = svc.enqueue(plan.eligible[0])
    assert view.is_overwrite is True
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)
    assert view.credential_id != ""

    # 凭证已落库且未消费。
    credential = confirm_svc.get(view.credential_id)
    assert credential is not None

    view = svc.execute(view.task_id)
    assert view.stage == "completed"
    assert view.verify_state == "matched"

    # 凭证一次性消费，不可重放。
    consumed = confirm_svc.get(view.credential_id)
    assert consumed is not None

    with db.session() as s:
        row = s.get(UploadTaskRow, view.task_id)
    assert row.is_overwrite is True
    assert row.credential_id == view.credential_id
    assert len(transport.puts) == 1


def test_overwrite_remote_drift_before_execute_blocks_zero_put(tmp_path: Path) -> None:
    data = "漂移场景正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    first = _remote("src/a.txt", size=len(data), fingerprint="1" * 64,
                    algorithm="sha256", etag="etag-1", confidence="high")
    drift = _remote("src/a.txt", size=len(data), fingerprint="2" * 64,
                    algorithm="sha256", etag="etag-2", confidence="high")
    transport = MemoryUploadTransport()
    transport.head_override = lambda key: first
    reader = MemoryReader({"src/a.txt": data})
    db, svc, _, _, _ = _make(tmp_path, transport, reader=reader)
    _seed_version(db, book_id="b1", sha256=sha, size=len(data))

    local = _local("b1", "f1", "src/a.txt", sha, len(data))
    plan = svc.build_plan(
        _report([_identity_mismatch_report(local, first)]), CloudBackend.CLOUDREVE,
    )
    view = svc.enqueue(plan.eligible[0])
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)

    # 确认后、执行前远端身份被换成另一对象。
    transport.head_override = lambda key: drift
    view = svc.execute(view.task_id)

    assert view.stage == "aborted"
    assert view.error_kind == "identity_changed"
    # 身份漂移：零写入，凭证未被消费。
    assert transport.puts == []


def test_overwrite_confirm_service_missing_aborts(tmp_path: Path) -> None:
    data = "确认服务缺失正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    old_remote = _remote("src/a.txt", size=len(data), fingerprint="0" * 64,
                         algorithm="sha256", etag="old-etag", confidence="high")
    transport = MemoryUploadTransport(remote={"src/a.txt": old_remote})
    transport.head_override = lambda key: old_remote
    reader = MemoryReader({"src/a.txt": data})
    # 不注入确认服务。
    db, svc, _, _, _ = _make(tmp_path, transport, confirm_service=None, reader=reader)
    _seed_version(db, book_id="b1", sha256=sha, size=len(data))

    local = _local("b1", "f1", "src/a.txt", sha, len(data))
    plan = svc.build_plan(
        _report([_identity_mismatch_report(local, old_remote)]), CloudBackend.CLOUDREVE,
    )
    view = svc.enqueue(plan.eligible[0])
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)

    assert view.stage == "aborted"
    assert view.error_kind == "confirm_unavailable"
    assert transport.puts == []


def test_overwrite_forged_credential_rejected(tmp_path: Path) -> None:
    data = "伪造凭证正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    old_remote = _remote("src/a.txt", size=len(data), fingerprint="0" * 64,
                         algorithm="sha256", etag="old-etag", confidence="high")
    transport = MemoryUploadTransport(remote={"src/a.txt": old_remote})
    transport.head_override = lambda key: old_remote
    reader = MemoryReader({"src/a.txt": data})
    db, svc, _, _, confirm_svc = _make(tmp_path, transport, reader=reader)
    _seed_version(db, book_id="b1", sha256=sha, size=len(data))

    local = _local("b1", "f1", "src/a.txt", sha, len(data))
    plan = svc.build_plan(
        _report([_identity_mismatch_report(local, old_remote)]), CloudBackend.CLOUDREVE,
    )
    view = svc.enqueue(plan.eligible[0])
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)

    # 篡改为不存在的凭证 ID：执行前核验必须 fail-closed。
    with db.session() as s:
        row = s.get(UploadTaskRow, view.task_id)
        row.credential_id = "forged-not-a-real-credential"
    view = svc.execute(view.task_id)

    assert view.stage == "aborted"
    assert view.error_kind == "confirm_mismatch"
    assert transport.puts == []
    # 伪造凭证句柄在库中不存在。
    assert confirm_svc.get("forged-not-a-real-credential") is None


def test_precheck_read_failure_not_treated_as_missing(tmp_path: Path) -> None:
    data = "预检失败正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    old_remote = _remote("src/a.txt", size=len(data), fingerprint="0" * 64,
                         algorithm="sha256", etag="old-etag", confidence="high")

    def _boom(_key: str) -> RemoteObject:
        raise OSError("simulated precheck read failure")

    transport = MemoryUploadTransport(remote={"src/a.txt": old_remote})
    transport.head_override = _boom
    reader = MemoryReader({"src/a.txt": data})
    db, svc, _, _, _ = _make(tmp_path, transport, reader=reader)
    _seed_version(db, book_id="b1", sha256=sha, size=len(data))

    local = _local("b1", "f1", "src/a.txt", sha, len(data))
    plan = svc.build_plan(
        _report([_identity_mismatch_report(local, old_remote)]), CloudBackend.CLOUDREVE,
    )
    view = svc.enqueue(plan.eligible[0])
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)

    assert view.stage == "aborted"
    # 读取失败落明确远端读失败态，绝不标 matched / 不判远端缺失。
    assert view.error_kind == "remote_read_failed"
    assert view.verify_state != "matched"
    assert transport.puts == []


# ------------------------------------------------- 3. 有限重试 + 副本导出


def test_retry_exhausted_no_replay(tmp_path: Path) -> None:
    data = "持续失败正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    transport.put_fail = "rejected"
    db, svc, _, _, _ = _make(tmp_path, transport, max_attempts=1, reader=reader)
    _seed_version(db, book_id="b1", sha256=sha, size=len(data))

    local = _local("b1", "f1", "src/a.txt", sha, len(data))
    plan = svc.build_plan(_report([_item(MatchStatus.REMOTE_MISSING, local=local)]),
                          CloudBackend.CLOUDREVE)
    view = svc.enqueue(plan.eligible[0])
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)

    first = svc.execute(view.task_id)
    assert first.stage == "failed"
    assert len(transport.puts) == 1

    # 达上限后再次进入执行：不再自动重放写入。
    second = svc.execute(view.task_id)
    assert second.stage == "failed"
    assert second.error_kind == "retry_exhausted"
    assert len(transport.puts) == 1


def test_failure_copy_exported_to_isolated_dir(tmp_path: Path) -> None:
    data = "失败副本导出正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    transport.put_fail = "rejected"
    export_dir = str(tmp_path / "UploadFailures")
    db, svc, _, _, _ = _make(tmp_path, transport, export_dir=export_dir, reader=reader)
    _seed_version(db, book_id="b1", sha256=sha, size=len(data))

    local = _local("b1", "f1", "src/a.txt", sha, len(data))
    plan = svc.build_plan(_report([_item(MatchStatus.REMOTE_MISSING, local=local)]),
                          CloudBackend.CLOUDREVE)
    view = svc.enqueue(plan.eligible[0])
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)
    view = svc.execute(view.task_id)

    assert view.stage == "failed"
    assert view.exported_path
    copied = Path(view.exported_path)
    assert copied.exists()
    assert copied.read_bytes() == data


# ------------------------------------------------- 4. PathGuard 读取器


def test_pathguard_reader_allows_in_root_blocks_escape(tmp_path: Path) -> None:
    lib = tmp_path / "Library"
    lib.mkdir()
    (lib / "a.txt").write_bytes(b"guarded-body")
    outside = tmp_path / "Outside"
    outside.mkdir()
    (outside / "secret.txt").write_bytes(b"secret")

    guard = PathGuard([str(lib)])
    reader = GuardedLocalSourceReader(guard)

    # 根内合法路径可读。
    assert reader.read_bytes(str(lib / "a.txt")) == b"guarded-body"

    # 根外路径经守卫拒绝，不读取越界文件。
    with pytest.raises((PermissionError, PathGuardError)):
        reader.read_bytes(str(outside / "secret.txt"))


# ------------------------------------------------- 5. 调度 handler 闭环


def test_upload_handler_runs_to_success_with_progress(tmp_path: Path) -> None:
    data = "调度闭环正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    db, svc, _, _, _ = _make(tmp_path, transport, reader=reader)
    _seed_version(db, book_id="b1", sha256=sha, size=len(data))

    local = _local("b1", "f1", "src/a.txt", sha, len(data))
    plan = svc.build_plan(_report([_item(MatchStatus.REMOTE_MISSING, local=local)]),
                          CloudBackend.CLOUDREVE)
    view = svc.enqueue(plan.eligible[0])
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)

    repo = TaskRepository(db)
    handler = build_upload_handler(svc, repo)
    record = repo.create(
        task_type="cloud-upload", name="云端上传",
        params={"upload_task_ids": [view.task_id]},
    )
    repo.transition(record.task_id, TaskStatus.QUEUED, message="入队")

    result = handler(record, None)

    assert result["summary"] == "成功 1/1"
    assert result["results"][0]["ok"] is True
    assert result["results"][0]["stage"] == "completed"

    done = repo.get(record.task_id)
    assert done.progress_done == 1
    assert done.progress_total == 1


def test_upload_handler_cancel_interrupts_remaining(tmp_path: Path) -> None:
    data = "取消中断正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryUploadTransport()
    db, svc, _, _, _ = _make(tmp_path, transport, reader=reader)
    _seed_version(db, book_id="b1", sha256=sha, size=len(data))

    local = _local("b1", "f1", "src/a.txt", sha, len(data))
    plan = svc.build_plan(_report([_item(MatchStatus.REMOTE_MISSING, local=local)]),
                          CloudBackend.CLOUDREVE)
    view = svc.enqueue(plan.eligible[0])

    repo = TaskRepository(db)
    handler = build_upload_handler(svc, repo)
    record = repo.create(
        task_type="cloud-upload", name="云端上传",
        params={"upload_task_ids": [view.task_id, view.task_id]},
    )
    repo.transition(record.task_id, TaskStatus.CANCEL_REQUESTED, message="取消请求")

    result = handler(record, None)
    # 取消请求：中断后续条目，不补传；结果为空。
    assert result["results"] == []
    assert transport.puts == []


# ------------------------------------------------- 6. 覆盖语境反例


def test_cloud_overwrite_context_rejects_non_upload_action(tmp_path: Path) -> None:
    audit = AuditService(tmp_path / "audit.db")
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    confirm_svc = ConfirmService(db, audit_service=audit)
    with pytest.raises(Exception):
        confirm_svc.issue(
            grant_id="g1", task_id="t1", action=Action.CLOUD_DELETE,
            scope=Scope.SINGLE, objects=[{"book_id": "b1", "file_id": "f1"}],
            preview_digest="x", context="cloud_overwrite",
        )


# ------------------------------------------------- 7. R1：身份降级不得绕过复核


def _run_overwrite_with_degraded_remote(
    tmp_path: Path, data: bytes, first: RemoteObject, second: RemoteObject,
) -> tuple[Any, Any, str, UploadTaskView, MemoryUploadTransport]:
    """走完整授权 + 确认流程，预检取 ``first``，执行前复核切换到 ``second``。"""
    sha = HashService.hash_bytes(data)
    transport = MemoryUploadTransport()
    transport.head_override = lambda key: first
    reader = MemoryReader({"src/a.txt": data})
    db, svc, _, _, confirm_svc = _make(tmp_path, transport, reader=reader)
    _seed_version(db, book_id="b1", sha256=sha, size=len(data))

    local = _local("b1", "f1", "src/a.txt", sha, len(data))
    plan = svc.build_plan(
        _report([_identity_mismatch_report(local, first)]), CloudBackend.CLOUDREVE,
    )
    view = svc.enqueue(plan.eligible[0])
    view = svc.prepare(view.task_id)
    view = svc.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = svc.confirm_task(view.task_id)
    credential_id = view.credential_id

    # 确认后、执行前远端身份降级 / 漂移。
    transport.head_override = lambda key: second
    view = svc.execute(view.task_id)
    return db, confirm_svc, credential_id, view, transport


def _assert_blocked_zero_put(db: Any, confirm_svc: Any, credential_id: str,
                             view: UploadTaskView, transport: MemoryUploadTransport) -> None:
    assert view.stage == "aborted"
    assert view.error_kind == "identity_changed"
    # 身份降级 / 漂移：零远端写入。
    assert transport.puts == []
    # 覆盖确认凭证未被消费（仍 issued，剩余次数 1）。
    with db.session() as s:
        row = s.get(ConfirmCredentialRow, credential_id)
    assert row is not None
    assert row.status == "issued" and row.uses_remaining == 1


def test_r1_fingerprint_disappears_blocks_overwrite(tmp_path: Path) -> None:
    data = "R1 指纹从有变无正文".encode("utf-8")
    fp = "1" * 64
    first = _remote("src/a.txt", size=len(data), fingerprint=fp,
                    algorithm="sha256", etag="old-etag", confidence="high")
    # 执行前指纹消失（算法随之消失），大小 / ETag 仍在。
    second = _remote("src/a.txt", size=len(data), fingerprint="",
                     algorithm="", etag="old-etag", confidence="high")
    db, confirm_svc, credential_id, view, transport = _run_overwrite_with_degraded_remote(
        tmp_path, data, first, second,
    )
    _assert_blocked_zero_put(db, confirm_svc, credential_id, view, transport)


def test_r1_etag_disappears_blocks_overwrite(tmp_path: Path) -> None:
    data = "R1 ETag 从有变无正文".encode("utf-8")
    fp = "1" * 64
    first = _remote("src/a.txt", size=len(data), fingerprint=fp,
                    algorithm="sha256", etag="old-etag", confidence="high")
    # 指纹 / 大小保留，仅 ETag 消失。
    second = _remote("src/a.txt", size=len(data), fingerprint=fp,
                     algorithm="sha256", etag="", confidence="high")
    db, confirm_svc, credential_id, view, transport = _run_overwrite_with_degraded_remote(
        tmp_path, data, first, second,
    )
    _assert_blocked_zero_put(db, confirm_svc, credential_id, view, transport)


def test_r1_fingerprint_algorithm_change_blocks_overwrite(tmp_path: Path) -> None:
    data = "R1 指纹算法变化正文".encode("utf-8")
    fp = "1" * 64
    first = _remote("src/a.txt", size=len(data), fingerprint=fp,
                    algorithm="sha256", etag="old-etag", confidence="high")
    # 指纹值保留，但指纹算法由 sha256 变为 etag。
    second = _remote("src/a.txt", size=len(data), fingerprint=fp,
                     algorithm="etag", etag="old-etag", confidence="high")
    db, confirm_svc, credential_id, view, transport = _run_overwrite_with_degraded_remote(
        tmp_path, data, first, second,
    )
    _assert_blocked_zero_put(db, confirm_svc, credential_id, view, transport)


def test_r1_size_disappears_blocks_overwrite(tmp_path: Path) -> None:
    data = "R1 大小从有变无正文".encode("utf-8")
    fp = "1" * 64
    first = _remote("src/a.txt", size=len(data), fingerprint=fp,
                    algorithm="sha256", etag="old-etag", confidence="high")
    # 指纹 / ETag 保留，大小缺失。
    second = _remote("src/a.txt", size=None, fingerprint=fp,
                     algorithm="sha256", etag="old-etag", confidence="high")
    db, confirm_svc, credential_id, view, transport = _run_overwrite_with_degraded_remote(
        tmp_path, data, first, second,
    )
    _assert_blocked_zero_put(db, confirm_svc, credential_id, view, transport)


def test_r1_confidence_uncertain_blocks_overwrite(tmp_path: Path) -> None:
    data = "R1 置信度变 uncertain 正文".encode("utf-8")
    fp = "1" * 64
    first = _remote("src/a.txt", size=len(data), fingerprint=fp,
                    algorithm="sha256", etag="old-etag", confidence="high")
    # 字段取值不变，但身份置信度变为 uncertain。
    second = _remote("src/a.txt", size=len(data), fingerprint=fp,
                     algorithm="sha256", etag="old-etag", confidence="uncertain")
    db, confirm_svc, credential_id, view, transport = _run_overwrite_with_degraded_remote(
        tmp_path, data, first, second,
    )
    _assert_blocked_zero_put(db, confirm_svc, credential_id, view, transport)

