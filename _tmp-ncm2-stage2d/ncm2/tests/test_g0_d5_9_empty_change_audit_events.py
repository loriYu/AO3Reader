"""G0 · D5-9 空变更授权 / 审计语义证据：直查 AuditService 事件存储（隔离环境）。

既有 R3 用例只核对 writer 操作记录（``list_records``）为空；本文件直查审计事件表，
补充证据：有效绑定空变更不落 ``EXEC_SUCCESS`` 伪成功事件、不消费 ONCE 授权；缺绑定 /
撤销 / 过期拒绝路径按现有安全约定留痕，零写入副作用。

不修改 Outcome 枚举、不增加伪造成功事件、不改变 ONCE 语义；审计存储不可用
（``db=None``）时查询返回空列表，不得据此断言“无审计事件”。

口径：真实 ``GrantService`` + writer + 真实 ``ProtectedOperationEntry``
（``isolated_test=False``）+ 真实 ``AuditService`` 入库；tmp_path 隔离库，不写正式库、
不接真实云盘。
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.models import OP_BATCH_COMPLETION  # noqa: F401
from ncm2.library.orm import BookRow
from ncm2.library.seed import seed_sample
from ncm2.library.writer import LibraryWriter
from ncm2.security import (
    Action,
    AuditService,
    GrantObject,
    GrantService,
    Mode,
    Scope,
    SecurityContext,
    Source,
)
from ncm2.security.audit_service import EVENT_EXEC_SUCCESS, EVENT_PERMISSION_DENIED
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.grant_binding import AuthorizationBinding
from ncm2.security.issuer import PermitIssuer
from ncm2.tasks import GrantedTaskService, TaskRepository, TaskScheduler

BID1 = "a10000000000000000000000000001"
TITLE_BID1 = "河上月色"
FINISHED = "已完结"


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


@pytest.fixture()
def chain(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    seed_sample(db)

    grant_service = GrantService(db)
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    sec_ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(sec_ctx)
    audit_service = AuditService(db)
    entry = ProtectedOperationEntry(
        guard, hs, issuer, sec_ctx, paths.temp,
        database=db, grant_service=grant_service, audit_service=audit_service,
    )

    repo = TaskRepository(db)
    writer = LibraryWriter(db, entry, grant_service)
    scheduler = TaskScheduler(repo, entry=entry)
    grant_tasks = GrantedTaskService(repo, grant_service, scheduler=scheduler, isolated_test=True)

    yield {
        "paths": paths, "db": db, "grant_service": grant_service, "entry": entry,
        "repo": repo, "writer": writer, "scheduler": scheduler,
        "grant_tasks": grant_tasks, "audit": audit_service,
    }
    scheduler.stop()
    db.close()


def _title(db: Database, book_id: str) -> str:
    with db.session() as s:
        return s.get(BookRow, book_id).title


def _records(writer: LibraryWriter, book_id: str) -> list:
    return writer.list_records(book_id)


def _register(chain: dict, book_id: str, draft: dict):
    grant_tasks = chain["grant_tasks"]
    params = {"book_id": book_id, "draft": draft}
    return grant_tasks.register_request(
        task_type="meta-edit", name="空变更编辑", params=params,
        action=Action.METADATA_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=[GrantObject(book_id=book_id)], target_drive="local",
        target_path=book_id, mode=Mode.HOME,
    )


def _binding(chain: dict, task, book_id: str) -> AuthorizationBinding:
    return chain["grant_tasks"].resolve_binding(
        task, object_provider=lambda _t: [GrantObject(book_id=book_id)],
    )


# ------------------------------------------------- 1. 有效绑定空变更：无伪成功事件


def test_valid_binding_empty_change_no_success_event(chain):
    db, repo, grant_service, writer, audit = (
        chain["db"], chain["repo"], chain["grant_service"], chain["writer"], chain["audit"],
    )
    draft = {"completion": FINISHED}
    task, pending = _register(chain, BID1, draft)
    chain["grant_tasks"].confirm_and_enqueue(pending.grant_id)
    binding = _binding(chain, repo.get(task.task_id), BID1)

    res = writer.apply_edit(BID1, draft, binding=binding)

    assert res.ok
    assert res.payload and res.payload.get("changed") is False
    assert _title(db, BID1) == TITLE_BID1
    assert _records(writer, BID1) == []

    # 不消费一次性授权：保持 ISSUED、剩余 1 次。
    grant = grant_service.get(pending.grant_id)
    assert grant.status == "issued"
    assert grant.uses_remaining == 1

    # 直查审计事件表：不得产生 EXEC_SUCCESS 伪成功事件。
    success = audit.list_events(grant_id=pending.grant_id, event_type=EVENT_EXEC_SUCCESS)
    assert success == []
    assert audit.list_events(grant_id=pending.grant_id) == []


# ------------------------------------------------- 2. 缺绑定：拒绝，零写入、无伪成功


def test_missing_binding_empty_change_no_success_event(chain):
    db, writer, audit = chain["db"], chain["writer"], chain["audit"]
    draft = {"completion": FINISHED}

    res = writer.apply_edit(BID1, draft, binding=None)

    assert not res.ok
    assert "缺少持久化授权绑定" in (res.reason or "")
    assert _title(db, BID1) == TITLE_BID1
    assert _records(writer, BID1) == []
    # 缺绑定早退路径不经过受保护执行入口，不得落成功事件。
    assert audit.list_events(event_type=EVENT_EXEC_SUCCESS) == []


# ------------------------------------------------- 3. 撤销绑定：拒绝并留拒绝审计


def test_revoked_binding_empty_change_denied_audited(chain):
    db, grant_service, writer, audit = (
        chain["db"], chain["grant_service"], chain["writer"], chain["audit"],
    )
    draft = {"completion": FINISHED}
    task, pending = _register(chain, BID1, draft)
    issued = grant_service.confirm(pending.grant_id)
    grant_service.revoke(issued.grant_id, "测试撤销")

    record = grant_service.get(issued.grant_id)
    binding = AuthorizationBinding.from_record(
        record, objects=[GrantObject(book_id=BID1)],
        param_digest=GrantService._param_digest({"book_id": BID1, "draft": draft}),
        preview_digest=record.preview_digest,
    )

    res = writer.apply_edit(BID1, draft, binding=binding)

    assert not res.ok
    assert _title(db, BID1) == TITLE_BID1
    assert _records(writer, BID1) == []
    assert grant_service.get(issued.grant_id).status == "revoked"
    # 拒绝路径落 PERMISSION_DENIED 审计；不得产生成功事件。
    denied = audit.list_events(grant_id=issued.grant_id, event_type=EVENT_PERMISSION_DENIED)
    assert len(denied) >= 1
    assert audit.list_events(grant_id=issued.grant_id, event_type=EVENT_EXEC_SUCCESS) == []


# ------------------------------------------------- 3b. 过期绑定：拒绝并留拒绝审计


def test_expired_binding_empty_change_denied_audited(chain):
    db, grant_service, writer, audit = (
        chain["db"], chain["grant_service"], chain["writer"], chain["audit"],
    )
    draft = {"completion": FINISHED}
    _task, pending = _register(chain, BID1, draft)
    issued = grant_service.confirm(pending.grant_id)
    grant_service.expire(issued.grant_id, "测试过期")

    record = grant_service.get(issued.grant_id)
    binding = AuthorizationBinding.from_record(
        record, objects=[GrantObject(book_id=BID1)],
        param_digest=GrantService._param_digest({"book_id": BID1, "draft": draft}),
        preview_digest=record.preview_digest,
    )

    res = writer.apply_edit(BID1, draft, binding=binding)

    assert not res.ok
    assert _title(db, BID1) == TITLE_BID1
    assert _records(writer, BID1) == []
    assert grant_service.get(issued.grant_id).status == "expired"
    denied = audit.list_events(grant_id=issued.grant_id, event_type=EVENT_PERMISSION_DENIED)
    assert len(denied) >= 1
    assert audit.list_events(grant_id=issued.grant_id, event_type=EVENT_EXEC_SUCCESS) == []


# ------------------------------------------------- 4. 审计存储不可用边界


def test_audit_unavailable_listing_returns_empty_without_inference():
    """审计服务未装配（``db=None``）：事件查询返回空列表；用例报告边界——
    此时空列表表示“无法读取审计存储”，不得据此断言“无审计事件”。"""
    audit = AuditService(None)
    assert audit.list_events(grant_id="any") == []
    assert audit.list_events(event_type=EVENT_EXEC_SUCCESS) == []
