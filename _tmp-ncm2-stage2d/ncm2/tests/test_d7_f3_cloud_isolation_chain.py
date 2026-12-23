"""D7 批次 F · F3 云端隔离集成补测（仅 Mock 适配器，隔离库 / 临时目录）。

只编排既有 E1 对账模型、E2 上传核验补缺、E3 删除工作流，不新增业务实现。
在同一隔离库内串联：本地版本身份 → 上传核验 MATCHED → 同一对象删除复核 GONE；
并覆盖 OFFICE 闸门拒绝、远端读取失败 fail-closed。

全部远端交互经注入内存 Mock，不连真实小蓝云盘 / 缤纷云 / 小蓝 S4，不持真实凭据，
不触碰正式资料。断言以数据库实际持久化结果为准。本文件为隔离 Mock 演练，不代表
真实云端链路已验证。
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pytest
from sqlalchemy import select

from ncm2.cloud import CloudBackend, DeleteService, UploadService
from ncm2.cloud.base import RemoteObject
from ncm2.cloud.reconcile import LocalItem, MatchStatus, ReconcileItem, ReconcileReport
from ncm2.core.hash_service import HashService
from ncm2.db.database import Database
from ncm2.library.orm import (
    AuthGrantRow,
    AuditIntentRow,
    BookRow,
    BookVersionRow,
    DeleteTaskRow,
    UploadTaskRow,
    VERSION_STATUS_CURRENT,
)
from ncm2.security import (
    Action,
    AuditService,
    ConfirmService,
    GrantService,
    Mode,
    PolicyGate,
    Scope,
    Source,
)
from ncm2.security.mode_registry import ModeRegistry


# ---------------------------------------------------------------- Mock 夹具

class MemoryReader:
    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = dict(files)

    def read_bytes(self, source_path: str) -> bytes:
        if source_path not in self.files:
            raise FileNotFoundError(source_path)
        return self.files[source_path]


class MemoryCloudTransport:
    """内存远端对象表；同时支持上传 put/head 与删除 delete/head，记录调用。

    ``head_override`` 可注入远端现状或抛异常；实现方不做授权判定，授权 / 审计在
    编排服务层完成。
    """

    def __init__(self) -> None:
        self.objects: dict[str, RemoteObject] = {}
        self.puts: list[dict[str, Any]] = []
        self.heads: list[dict[str, Any]] = []
        self.deletes: list[dict[str, Any]] = []
        self.head_override: Optional[Any] = None
        self.put_override: Optional[Any] = None

    # 上传
    def put_object(self, backend: Any, key: str, data: bytes, *,
                   sha256: str, size: int, chunk_size: int = 0) -> Any:
        from ncm2.cloud import UploadResult
        if self.put_override is not None:
            return self.put_override(key, data)
        self.puts.append({"key": key, "size": size, "sha256": sha256})
        etag = f"etag-{len(data)}-{sha256[:8]}"
        self.objects[key] = RemoteObject(
            backend=getattr(backend, "value", str(backend)), key=key,
            normalized_path=key, name=key.rsplit("/", 1)[-1], size=len(data),
            last_modified=datetime.now(timezone.utc), fingerprint=sha256,
            fingerprint_algorithm="sha256", etag=etag, identity_confidence="high",
            version_snapshot="v1",
        )
        return UploadResult(ok=True, status=200, remote_size=len(data), etag=etag,
                            fingerprint=sha256, fingerprint_algorithm="sha256")

    # 读取（上传 / 删除共用）
    def head_object(self, backend: Any, key: str) -> Optional[RemoteObject]:
        self.heads.append({"key": key})
        if self.head_override is not None:
            return self.head_override(key)
        return self.objects.get(key)

    # 删除
    def delete_object(self, backend: Any, key: str, *,
                      fingerprint: str, size: Optional[int], etag: str = "") -> Any:
        from ncm2.cloud import DeleteResult
        self.deletes.append({"key": key, "fingerprint": fingerprint, "size": size})
        self.objects.pop(key, None)
        return DeleteResult(
            ok=True, status=200, outcome="deleted",
            remote_size=size, etag=etag, fingerprint=fingerprint,
            fingerprint_algorithm="sha256" if fingerprint else "",
        )


def _home() -> ModeRegistry:
    return ModeRegistry(Mode.HOME.value, "rw", available=True)


def _office() -> ModeRegistry:
    return ModeRegistry(Mode.OFFICE.value, "rw", available=True)


def _seed_version(db: Database, *, book_id: str, sha256: str, size: int) -> None:
    with db.session() as s:
        s.add(BookRow(book_id=book_id))
        s.add(BookVersionRow(
            version_id="v-initial", book_id=book_id, source_path="",
            sha256=sha256, size=size, status=VERSION_STATUS_CURRENT, relation="initial",
        ))


def _report_missing(local: LocalItem) -> ReconcileReport:
    item = ReconcileItem(status=MatchStatus.REMOTE_MISSING, basis="mock", local=local)
    return ReconcileReport(
        items=[item], summary={MatchStatus.REMOTE_MISSING.value: 1},
        incomplete=False, backend="cloudreve", generated_at=datetime.now(timezone.utc),
        local_count=1, remote_count=0,
    )


def _make_upload(db: Database, registry: ModeRegistry, transport: MemoryCloudTransport,
                  reader: MemoryReader) -> UploadService:
    gate = PolicyGate(provider=registry)
    grant_service = GrantService(db)
    audit_service = AuditService(db)
    return UploadService(
        db, gate=gate, registry=registry, grant_service=grant_service,
        audit=audit_service, transports={"cloudreve": transport},
        reader=reader, hash_service=HashService(),
    )


def _make_delete(db: Database, registry: ModeRegistry, transport: MemoryCloudTransport) -> DeleteService:
    gate = PolicyGate(provider=registry)
    grant_service = GrantService(db)
    confirm_service = ConfirmService(db)
    audit_service = AuditService(db)
    return DeleteService(
        db, gate=gate, registry=registry, grant_service=grant_service,
        confirm_service=confirm_service, audit=audit_service,
        transports={"cloudreve": transport},
    )


# ---------------------------------------------------------------- 主链串联

def test_f3_upload_then_delete_closed_loop(tmp_path: Path) -> None:
    """同一隔离库：上传核验 MATCHED → 删除复核 GONE；DB 任务状态与身份一致。"""
    data = "F3 云端隔离串联正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    size = len(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryCloudTransport()
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    _seed_version(db, book_id="b1", sha256=sha, size=size)

    upload = _make_upload(db, _home(), transport, reader)
    local = LocalItem(
        book_id="b1", file_id="f1", normalized_path="src/a.txt",
        title="示例", author="作者", sha256=sha, size=size, source_path="src/a.txt",
    )
    plan = upload.build_plan(_report_missing(local), CloudBackend.CLOUDREVE)
    assert len(plan.eligible) == 1
    view = upload.enqueue(plan.eligible[0])
    view = upload.prepare(view.task_id)
    view = upload.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = upload.confirm_task(view.task_id)
    view = upload.execute(view.task_id)

    assert view.stage == "completed"
    assert view.verify_state == "matched"
    # DB 上传任务落库且指纹对齐本地版本身份。
    with db.session() as s:
        up_rows = s.scalars(select(UploadTaskRow)).all()
    assert len(up_rows) == 1
    up = up_rows[0]
    assert up.status == "completed"
    assert up.verify_state == "matched"
    assert up.local_sha256 == sha
    assert up.local_size == size
    assert "src/a.txt" in transport.objects

    # 同一对象经删除工作流闭环：预览 → 授权 → 确认 → 删除 → 复核已不存在。
    from ncm2.cloud import DeleteCandidate, RemoteTargetSnapshot

    delete = _make_delete(db, _home(), transport)
    snapshot = RemoteTargetSnapshot(
        backend=CloudBackend.CLOUDREVE, key="src/a.txt", book_id="b1", file_id="f1",
        fingerprint=sha, fingerprint_algorithm="sha256", size=size, etag=view.remote_etag,
        identity_confidence="high", version_snapshot="v1",
    )
    cand = DeleteCandidate(snapshot=snapshot, scope=Scope.SINGLE, object_count=1,
                           basis="用户明确选定该对象")
    dv = delete.enqueue(cand)
    dv = delete.preview(dv.task_id)
    dv = delete.request_authorization(dv.task_id, source=Source.CONFIRMED, scope=Scope.SINGLE)
    dv = delete.confirm_task(dv.task_id)
    credential = delete._confirm.get(dv.credential_id)  # noqa: SLF001
    dv = delete.execute(dv.task_id, credential)

    assert dv.stage == "completed"
    assert dv.verify_state == "gone"
    with db.session() as s:
        del_rows = s.scalars(select(DeleteTaskRow)).all()
    assert len(del_rows) == 1
    assert del_rows[0].status == "completed"
    assert del_rows[0].verify_state == "gone"
    assert "src/a.txt" not in transport.objects
    db.close()


# ---------------------------------------------------------------- 拒绝路径

def test_f3_office_cloud_upload_denied_zero_call(tmp_path: Path) -> None:
    """OFFICE 模式上传被闸门拒绝：远端 put / head 调用为零，不产生上传任务。"""
    data = b"office-deny"
    sha = HashService.hash_bytes(data)
    reader = MemoryReader({"src/a.txt": data})
    transport = MemoryCloudTransport()
    db = Database(tmp_path / "ncm2.db")
    db.create_all()

    upload = _make_upload(db, _office(), transport, reader)
    local = LocalItem(
        book_id="b1", file_id="f1", normalized_path="src/a.txt",
        title="示例", author="作者", sha256=sha, size=len(data), source_path="src/a.txt",
    )
    plan = upload.build_plan(_report_missing(local), CloudBackend.CLOUDREVE)
    view = upload.enqueue(plan.eligible[0])
    view = upload.prepare(view.task_id)
    # 闸门阻断在授权阶段：OFFICE 默认禁止 CLOUD_UPLOAD，远端零调用。
    with pytest.raises(Exception):
        upload.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    assert transport.puts == []
    assert transport.heads == []
    with db.session() as s:
        rows = s.scalars(select(UploadTaskRow)).all()
    # 拒绝任务未进入完成 / 核验成功态。
    assert all(r.verify_state != "matched" for r in rows)
    db.close()


def _seed_upload_chain(db: Database, upload: UploadService, transport: MemoryCloudTransport,
                       reader: MemoryReader, data: bytes) -> tuple[Any, LocalItem, str]:
    sha = HashService.hash_bytes(data)
    local = LocalItem(
        book_id="b1", file_id="f1", normalized_path="src/a.txt",
        title="示例", author="作者", sha256=sha, size=len(data), source_path="src/a.txt",
    )
    plan = upload.build_plan(_report_missing(local), CloudBackend.CLOUDREVE)
    view = upload.enqueue(plan.eligible[0])
    view = upload.prepare(view.task_id)
    view = upload.request_authorization(view.task_id, source=Source.DEFAULT, scope=Scope.SINGLE)
    view = upload.confirm_task(view.task_id)
    return view, local, sha


def test_f3_head_exception_settles_failed_no_success(tmp_path: Path) -> None:
    """远端核验读取抛异常：任务落明确 FAILED / 可恢复态，不遗留 UPLOADING 非终态。

    断言 DB 最终状态：status=failed、verify_state=unverified、error_kind=transport_error；
    授权未消费（revoked）；审计意图 outcome=failed；远端调用次数可核对；恢复时不盲目重放上传。
    异常不被吞掉：execute 仍向上抛出原 OSError。
    """
    data = "远端核验读取失败正文".encode("utf-8")
    reader = MemoryReader({"src/a.txt": data})

    def _boom(_key: str) -> Optional[RemoteObject]:
        raise OSError("simulated remote head failure")

    transport = MemoryCloudTransport()
    transport.head_override = _boom
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    _seed_version(db, book_id="b1", sha256=HashService.hash_bytes(data), size=len(data))

    upload = _make_upload(db, _home(), transport, reader)
    view, _, _ = _seed_upload_chain(db, upload, transport, reader, data)

    # 异常上抛（不吞掉、不伪造成功）。
    with pytest.raises(OSError):
        upload.execute(view.task_id)

    with db.session() as s:
        row = s.scalars(select(UploadTaskRow)).first()
        grant = s.get(AuthGrantRow, row.grant_id)
        intent = s.scalars(select(AuditIntentRow).where(AuditIntentRow.task_id == row.task_id)).first()

    # 任务落明确失败 / 可恢复态，不遗留执行中，不标核验成功。
    assert row.status == "failed"
    assert row.verify_state == "unverified"
    assert row.error_kind == "transport_error"
    assert row.status != "completed"
    assert row.verify_state != "matched"
    # 授权未消费，已回收（revoked），不被复用。
    assert grant.status == "revoked"
    assert grant.consumed_at is None
    # 审计意图按失败闭环。
    assert intent is not None
    assert intent.outcome == "failed"
    # 远端调用：put 已发生 1 次，head 1 次（抛异常）；无第二次上传。
    assert len(transport.puts) == 1
    assert len(transport.heads) == 1

    # 恢复流程：head 仍异常 → 落 recover_read_error 待核验，不产生第二次 put。
    puts_before = len(transport.puts)
    views = upload.recover_pending()
    assert len(views) == 1
    assert views[0].stage == "failed"
    assert views[0].error_kind == "retry_pending"
    assert len(transport.puts) == puts_before
    db.close()


def test_f3_put_exception_failed_zero_head(tmp_path: Path) -> None:
    """上传写入抛异常：任务落 FAILED，零 head 调用，授权回收、审计失败，无远端对象。"""
    data = "远端写入失败正文".encode("utf-8")
    reader = MemoryReader({"src/a.txt": data})

    def _boom(_key: str, _data: bytes) -> Any:
        raise OSError("simulated remote put failure")

    transport = MemoryCloudTransport()
    transport.put_override = _boom
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    _seed_version(db, book_id="b1", sha256=HashService.hash_bytes(data), size=len(data))

    upload = _make_upload(db, _home(), transport, reader)
    view, _, _ = _seed_upload_chain(db, upload, transport, reader, data)

    with pytest.raises(OSError):
        upload.execute(view.task_id)

    with db.session() as s:
        row = s.scalars(select(UploadTaskRow)).first()
        grant = s.get(AuthGrantRow, row.grant_id)
        intent = s.scalars(select(AuditIntentRow).where(AuditIntentRow.task_id == row.task_id)).first()

    assert row.status == "failed"
    assert row.verify_state == "unverified"
    assert row.error_kind == "transport_error"
    assert grant.status == "revoked"
    assert grant.consumed_at is None
    assert intent is not None and intent.outcome == "failed"
    # 写入未成功：零 head 核验，无远端对象落库。
    assert transport.heads == []
    assert transport.objects == {}
    db.close()
