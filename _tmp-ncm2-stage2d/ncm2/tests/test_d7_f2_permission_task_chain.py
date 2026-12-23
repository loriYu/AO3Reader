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
from ncm2.library.orm import AuditIntentRow, AuthGrantRow, BookRow
from ncm2.library.seed import seed_sample
from ncm2.library.writer import LibraryWriter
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

BID1 = "a10000000000000000000000000001"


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


# ---------------------------------------------------------------- 完整执行链 + 审计落库

@pytest.fixture()
def full_chain(tmp_path: Path):
    """完整授权任务执行链路装配：seed 样本 + 可信入口 + 调度器 + meta-edit 处理句柄。"""
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    seed_sample(db)

    grant_service = GrantService(db)
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    audit_service = AuditService(db)
    entry = ProtectedOperationEntry(
        guard, hs, issuer, ctx, paths.temp,
        database=db, grant_service=grant_service, audit_service=audit_service,
    )
    writer = LibraryWriter(db, entry, grant_service)
    repo = TaskRepository(db)
    scheduler = TaskScheduler(repo, entry=entry)
    grant_tasks = GrantedTaskService(repo, grant_service, scheduler=scheduler, isolated_test=True)

    def meta_handler(task: object, _entry: object) -> dict[str, object]:
        params = TaskRepository.params(task)
        book_id = str(params["book_id"])
        binding = grant_tasks.resolve_binding(
            task,  # type: ignore[arg-type]
            object_provider=lambda _t: [GrantObject(book_id=book_id)],
        )
        res = writer.apply_edit(
            book_id, params["draft"], task_id=task.task_id,  # type: ignore[attr-defined]
            binding=binding,
        )
        if not res.ok:
            raise PermissionError(res.reason)
        return {"summary": f"元数据写回 {book_id}"}

    scheduler.register("meta-edit", meta_handler)

    yield {
        "paths": paths, "db": db, "grant_service": grant_service, "audit": audit_service,
        "entry": entry, "repo": repo, "writer": writer,
        "scheduler": scheduler, "grant_tasks": grant_tasks,
    }
    scheduler.stop()
    db.close()


def _wait(repo: TaskRepository, task_id: str, status: TaskStatus, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = repo.get(task_id)
        if current.status == status.value:
            return
        time.sleep(0.01)
    current = repo.get(task_id)
    raise AssertionError(
        f"任务 {task_id} 未进入 {status.value}；实际={current.status} "
        f"error={current.error_code}: {current.error_message}"
    )


def test_f2_authorized_task_full_execution_persists_audit(full_chain):
    """登记 → 确认入队 → 调度实际执行 → 授权 consumed / 任务 SUCCEEDED / 审计事件落库。

    断言数据库实际持久化：授权一次性占用、目标资料写回、EXEC_SUCCESS 事件关联
    任务 / 授权 / 目标 / 结果、意图闭环；不只检查内存对象或准入返回值。
    """
    db, repo = full_chain["db"], full_chain["repo"]
    grant_tasks = full_chain["grant_tasks"]
    grant_service = full_chain["grant_service"]
    scheduler = full_chain["scheduler"]
    audit = full_chain["audit"]

    draft = {"title": "F2 定稿标题"}
    params = {"book_id": BID1, "draft": draft}
    objects = [GrantObject(book_id=BID1)]

    task, pending = grant_tasks.register_request(
        task_type="meta-edit", name="F2 完整执行", params=params,
        action=Action.METADATA_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=BID1, mode=Mode.HOME,
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
    finally:
        scheduler.stop()

    result = repo.result(task.task_id)
    assert result.outcome == "success"

    # 授权一次性占用：ISSUED → CONSUMED，不被复用。
    record = grant_service.get(pending.grant_id)
    assert record.status == "consumed"
    assert record.task_id == task.task_id

    # 隔离库标题被真实写回。
    with db.session() as s:
        assert s.get(BookRow, BID1).title == "F2 定稿标题"

    # 审计事件实际落库：EXEC_SUCCESS 关联任务 / 授权 / 目标 / 结果。
    events = audit.list_events(task_id=task.task_id)
    success = [e for e in events if e["event_type"] == "EXEC_SUCCESS"]
    assert len(success) == 1
    event = success[0]
    assert event["grant_id"] == pending.grant_id
    assert event["task_id"] == task.task_id
    assert event["target"] == BID1
    assert event["result"] == "success"

    # 意图记录闭环落库：业务 outcome 与审计 state 两维分别落位。
    with db.session() as s:
        rows = list(s.query(AuditIntentRow).filter_by(task_id=task.task_id))
    assert len(rows) == 1
    intent = rows[0]
    assert intent.outcome == "success"
    assert intent.status == "recorded"
    assert intent.audit_state == "recorded"
    assert intent.event_id


def test_f2_audit_persist_failure_fail_closed_via_scheduler(full_chain):
    """审计 STARTED 持久化不可用：经真实 TaskScheduler 执行，任务终态 FAILED、零副作用。

    链路：register_request → confirm_and_enqueue → 注入 mark_started=False →
    启动真实调度器，由注册的 meta-edit handler 实际执行 → 等待明确终态 FAILED。
    不直接调用 writer 代替调度器执行。

    断言 DB 持久化：任务最终为 FAILED（不残留 QUEUED / RUNNING 等非终态）；
    目标资料未改；授权按现有 ONCE 契约终态不可复用；意图 outcome=failed；
    无 EXEC_SUCCESS 成功事件；不因审计失败执行目标写入。
    """
    db, repo = full_chain["db"], full_chain["repo"]
    grant_tasks = full_chain["grant_tasks"]
    grant_service = full_chain["grant_service"]
    scheduler = full_chain["scheduler"]
    audit = full_chain["audit"]

    task, pending = grant_tasks.register_request(
        task_type="meta-edit", name="审计失败阻断(调度器)",
        params={"book_id": BID1, "draft": {"title": "阻断标题"}},
        action=Action.METADATA_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=[GrantObject(book_id=BID1)], target_drive="local", target_path=BID1,
        mode=Mode.HOME,
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)

    # 模拟 STARTED 在库 / journal 任一载体都未可靠登记成功（调度器执行前注入）。
    audit.mark_started = lambda *a, **k: False  # noqa: SLF001

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.FAILED)
    finally:
        scheduler.stop()

    # 任务最终为明确终态 FAILED，不残留 QUEUED / RUNNING 等非终态。
    final = repo.get(task.task_id)
    assert final.status == TaskStatus.FAILED.value

    # 零副作用：目标资料未被改写。
    with db.session() as s:
        assert s.get(BookRow, BID1).title != "阻断标题"

    # 授权终态：按现有 ONCE 契约，资格登记临界区先占用、STARTED 失败不回滚单次契约；
    # 授权已占用为 consumed、uses_remaining=0、consumed_at 已写，不可复用，
    # 不得残留 issued 被复用；占用与业务执行结果分离（占用成功不代表副作用落定）。
    record = grant_service.get(pending.grant_id)
    assert record.status == "consumed"
    assert record.uses_remaining == 0
    assert record.consumed_at is not None
    assert record.task_id == task.task_id

    # 意图按失败回写留痕；只落 EXEC_FAILURE，未产生 EXEC_SUCCESS 成功事件。
    with db.session() as s:
        rows = list(s.query(AuditIntentRow).filter_by(task_id=task.task_id))
    assert rows and rows[0].outcome == "failed"
    events = audit.list_events(task_id=task.task_id)
    assert not [e for e in events if e["event_type"] == "EXEC_SUCCESS"]
    assert any(e["event_type"] == "EXEC_FAILURE" and e.get("result") == "failed" for e in events)
