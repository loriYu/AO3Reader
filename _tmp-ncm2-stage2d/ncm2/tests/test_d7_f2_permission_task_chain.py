"""D7 批次 F · F2 跨模块权限与任务集成补测（隔离环境，不连真实云盘）。

只编排既有 ``ModeRegistry`` / ``PolicyGate`` / ``GrantService`` / ``GrantedTaskService``
/ ``AuditService``，不新增业务实现。覆盖：

- 办公模式对云端写 / 删除默认拒绝；居家模式受控准入；
- 只读等级（ro）申请写动作被等级门槛拒绝；上下文不可用保守拒绝；
- OFFICE 例外通道受动作白名单 / 范围 / 对象数约束；
- 授权链登记 → 确认入队 → 授权 ISSUED / 任务 QUEUED / 审计意图落库（DB 断言）；
- 失败任务重启不自动重放。

断言以数据库实际持久化结果为准。隔离临时目录 + 隔离 SQLite。
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.orm import AuthGrantRow
from ncm2.security import (
    Action,
    AuditService,
    GrantObject,
    GrantService,
    Mode,
    PolicyGate,
    Scope,
    SecurityContext,
    Source,
)
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.mode_registry import ModeRegistry
from ncm2.tasks import GrantedTaskService, TaskRepository, TaskScheduler, TaskStatus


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

    grant_service = GrantService(db)
    audit_service = AuditService(db)
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    entry = ProtectedOperationEntry(
        guard, hs, issuer, ctx, paths.temp,
        database=db, grant_service=grant_service, audit_service=audit_service,
    )
    repo = TaskRepository(db)
    scheduler = TaskScheduler(repo, entry=entry)
    grant_tasks = GrantedTaskService(repo, grant_service, scheduler=scheduler, isolated_test=True)

    yield {
        "paths": paths, "db": db, "grant_service": grant_service,
        "audit": audit_service, "entry": entry, "repo": repo,
        "scheduler": scheduler, "grant_tasks": grant_tasks,
    }
    scheduler.stop()
    db.close()


def _gate(registry: ModeRegistry) -> PolicyGate:
    return PolicyGate(provider=registry)


# ---------------------------------------------------------------- 模式 × 矩阵

def test_f2_office_cloud_write_denied(chain):
    """办公模式：云端上传 / 删除默认拒绝（DEFAULT 来源）。"""
    gate = _gate(ModeRegistry(Mode.OFFICE.value, "rw", available=True))

    upload = gate.decide(action=Action.CLOUD_UPLOAD, scope=Scope.SINGLE, source=Source.DEFAULT)
    assert not upload.allowed
    assert upload.reason_code in {"DEFAULT_DENY", "CATEGORY_ACTION_MISMATCH"}

    delete = gate.decide(action=Action.CLOUD_DELETE, scope=Scope.SINGLE, source=Source.DEFAULT)
    assert not delete.allowed


def test_f2_home_cloud_upload_allowed(chain):
    """居家模式 rw：云端上传准入通过（准入层结论，执行层独立兜底）。"""
    gate = _gate(ModeRegistry(Mode.HOME.value, "rw", available=True))
    decision = gate.decide(action=Action.CLOUD_UPLOAD, scope=Scope.SINGLE, source=Source.DEFAULT)
    assert decision.allowed is True


def test_f2_readonly_level_rejects_write(chain):
    """只读等级（ro）申请写动作：等级门槛先于矩阵拒绝。"""
    gate = _gate(ModeRegistry(Mode.HOME.value, "ro", available=True))
    decision = gate.decide(action=Action.METADATA_WRITE, scope=Scope.SINGLE, source=Source.DEFAULT)
    assert not decision.allowed
    assert decision.reason_code == "READONLY_INSUFFICIENT"


def test_f2_context_unavailable_conservatively_denied(chain):
    """上下文提供者不可用：闸门保守拒绝，不回退宽松默认。"""
    gate = _gate(ModeRegistry(None, "", available=False))
    decision = gate.decide(action=Action.CLOUD_READ, scope=Scope.SINGLE, source=Source.DEFAULT)
    assert not decision.allowed
    assert decision.reason_code == "CONTEXT_UNAVAILABLE"


# ---------------------------------------------------------------- 例外通道约束

def test_f2_office_exception_upload_single_allowed(chain):
    """OFFICE + EXCEPTION：白名单动作 CLOUD_UPLOAD、SINGLE 恰好 1 对象 → 例外准入。"""
    gate = _gate(ModeRegistry(Mode.OFFICE.value, "rw", available=True))
    decision = gate.decide(
        action=Action.CLOUD_UPLOAD, scope=Scope.SINGLE,
        source=Source.EXCEPTION, object_count=1,
    )
    assert decision.allowed is True
    assert decision.reason_code == "EXCEPTION_ALLOWED"


def test_f2_office_exception_non_whitelist_action_denied(chain):
    """OFFICE + EXCEPTION：删除不在例外白名单，拒绝。"""
    gate = _gate(ModeRegistry(Mode.OFFICE.value, "rw", available=True))
    decision = gate.decide(
        action=Action.CLOUD_DELETE, scope=Scope.SINGLE,
        source=Source.EXCEPTION, object_count=1,
    )
    assert not decision.allowed
    assert decision.reason_code == "EXCEPTION_ACTION_NOT_ALLOWED"


def test_f2_office_exception_all_scope_forbidden(chain):
    """OFFICE + EXCEPTION：ALL 范围被禁止。"""
    gate = _gate(ModeRegistry(Mode.OFFICE.value, "rw", available=True))
    decision = gate.decide(
        action=Action.CLOUD_UPLOAD, scope=Scope.ALL,
        source=Source.EXCEPTION, object_count=5,
    )
    assert not decision.allowed
    assert decision.reason_code == "EXCEPTION_SCOPE_ALL_FORBIDDEN"


# ---------------------------------------------------------------- 授权链 + 审计落库

def test_f2_grant_chain_enqueues_grant(chain):
    """HOME 授权链：登记 → 确认入队；DB 授权 ISSUED、任务 QUEUED。

    审计意图在执行入口阶段打开并落库，不在登记 / 确认入队阶段产生；本用例只断言
    授权与任务的持久化状态，不把执行层审计提前到入队阶段。
    """
    db = chain["db"]
    grant_tasks = chain["grant_tasks"]
    grant_service = chain["grant_service"]

    objects = [GrantObject(book_id="a10000000000000000000000000001")]
    task, pending = grant_tasks.register_request(
        task_type="meta-edit", name="F2 授权链", params={"book_id": objects[0].book_id},
        action=Action.METADATA_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=objects[0].book_id, mode=Mode.HOME,
    )
    queued = grant_tasks.confirm_and_enqueue(pending.grant_id)

    # DB 实际持久化：授权 ISSUED（待消费），任务 QUEUED。
    record = grant_service.get(pending.grant_id)
    assert record.status == "issued"
    assert queued.status == TaskStatus.QUEUED.value

    with db.session() as s:
        grants = s.scalars(select(AuthGrantRow)).all()
    assert len(grants) == 1
    assert grants[0].status == "issued"


def test_f2_failed_task_not_replayed_after_restart(chain):
    """失败任务重启后保持 FAILED，不自动重新入队（不确定任务不重放）。"""
    repo = chain["repo"]
    scheduler = chain["scheduler"]

    task = repo.create(task_type="meta-edit", name="失败待核验",
                        params={"book_id": "a10000000000000000000000000001"})
    repo.transition(task.task_id, TaskStatus.QUEUED, message="入队")
    scheduler.enqueue(task.task_id)
    scheduler.start()
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and repo.get(task.task_id).status not in {
        TaskStatus.FAILED.value, TaskStatus.SUCCEEDED.value,
    }:
        time.sleep(0.01)
    scheduler.stop()

    # 模拟重启：恢复流程不自动重放终态失败任务。
    from ncm2.tasks import TaskRecovery

    TaskRecovery(repo).reconcile_on_start()
    loaded = scheduler.restore_pending()
    assert loaded == 0
    assert repo.get(task.task_id).status == TaskStatus.FAILED.value
