"""D5-R2 · B1：空变更授权语义真实链路测试（隔离环境）。

整改背景：旧 ``apply_edit`` 在规范化结果为空（草稿与现状一致）时直接早退成功，
绕过 ``GrantService.verify`` 也不 consume，缺授权 / 伪造 / 撤销 / 漂移的空变更可
无核验通过。本轮裁定口径：

- **空变更不消费一次性授权**：无资料写入、无操作记录副作用，不构成需占用的
  一次性受保护副作用；
- **但早退前必须完成持久化授权只读核验**（``verify``，不占用）：缺授权 / 伪造 /
  已撤销 / 已过期 / 摘要漂移一律 fail-closed 拒绝；
- 核验通过的空变更返回 ``changed=False``，授权保持 ``ISSUED``（不悬挂占用）；
  未消费授权按既有重启失效 / 过期机制收口，不永久悬挂。

覆盖任务书五组：正常空变更、无授权空变更、伪造授权空变更、已撤销授权空变更、
参数漂移空变更；拒绝时不得产生资料写入或操作记录副作用。

口径：真实 ``GrantService`` + 真实任务仓储 / 调度器 + 生产形态执行入口 + 真实
writer，不用 Mock 冒充核心授权链；``tmp_path`` 隔离库，不写正式库、不接真实云盘。
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

import pytest

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.orm import BookRow
from ncm2.library.seed import seed_sample
from ncm2.library.writer import LibraryWriter
from ncm2.security import (
    Action,
    GrantObject,
    GrantService,
    Mode,
    Scope,
    SecurityContext,
    Source,
)
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.tasks import (
    GrantedTaskService,
    GrantTaskError,
    TaskRepository,
    TaskScheduler,
    TaskStatus,
)
from ncm2.tasks.models import TaskRecord

BID1 = "a10000000000000000000000000001"  # 已完结 · 标题"河上月色"
TITLE_BID1 = "河上月色"
FINISHED = "已完结"


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _wait(repo: TaskRepository, task_id: str, status: TaskStatus,
          timeout: float = 3.0) -> None:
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


@pytest.fixture()
def chain(tmp_path: Path):
    """生产形态全装配：授权服务 → 入口 → writer → 调度器 → 可信任务入口。"""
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
    entry = ProtectedOperationEntry(
        guard, hs, issuer, sec_ctx, paths.temp,
        database=db, grant_service=grant_service,
    )

    repo = TaskRepository(db)
    writer = LibraryWriter(db, entry, grant_service)
    scheduler = TaskScheduler(repo, entry=entry)
    grant_tasks = GrantedTaskService(repo, grant_service, scheduler=scheduler, isolated_test=True)

    def meta_handler(task: TaskRecord, _entry: object) -> dict:
        params = TaskRepository.params(task)
        book_id = str(params["book_id"])
        draft = params.get("draft") or {}
        binding = grant_tasks.resolve_binding(
            task, object_provider=lambda _t: [GrantObject(book_id=book_id)],
        )
        res = writer.apply_edit(book_id, draft, task_id=task.task_id, binding=binding)
        if not res.ok:
            raise PermissionError(res.reason)
        changed = bool(res.payload and res.payload.get("changed"))
        return {"summary": f"空变更 {book_id}", "changed": changed}

    scheduler.register("meta-edit", meta_handler)

    yield {
        "paths": paths, "db": db, "grant_service": grant_service, "entry": entry,
        "repo": repo, "writer": writer, "scheduler": scheduler,
        "grant_tasks": grant_tasks, "handler": meta_handler,
    }
    scheduler.stop()
    db.close()


def _title(db: Database, book_id: str) -> str:
    with db.session() as s:
        return s.get(BookRow, book_id).title


def _completion(db: Database, book_id: str) -> str:
    with db.session() as s:
        return s.get(BookRow, book_id).completion


def _records(writer: LibraryWriter, book_id: str) -> list:
    return writer.list_records(book_id)


def _register(chain: dict, *, book_id: str, draft: dict, params: dict) -> tuple[TaskRecord, object]:
    grant_tasks = chain["grant_tasks"]
    return grant_tasks.register_request(
        task_type="meta-edit", name="空变更编辑", params=params,
        action=Action.METADATA_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=[GrantObject(book_id=book_id)], target_drive="local",
        target_path=book_id, mode=Mode.HOME,
    )


# ======================================================================
# B1-1：有效授权空变更 → changed=False，不消费授权，无写入 / 留痕
# ======================================================================

def test_empty_change_valid_grant_not_consumed_no_side_effect(chain):
    db, repo = chain["db"], chain["repo"]
    grant_service, scheduler, writer = chain["grant_service"], chain["scheduler"], chain["writer"]

    # 草稿与现状一致：完结状态已是"已完结"，规范化后无字段变更。
    draft = {"completion": FINISHED}
    params = {"book_id": BID1, "draft": draft}
    task, pending = _register(chain, book_id=BID1, draft=draft, params=params)
    chain["grant_tasks"].confirm_and_enqueue(pending.grant_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
    finally:
        scheduler.stop()

    # 资料未被改写，也不落操作记录。
    assert _title(db, BID1) == TITLE_BID1
    assert _completion(db, BID1) == FINISHED
    assert _records(writer, BID1) == []

    # 空变更不消费一次性授权：保持 ISSUED，剩余次数仍为 1。
    grant = grant_service.get(pending.grant_id)
    assert grant.status == "issued"
    assert grant.uses_remaining == 1

    result = repo.result(task.task_id)
    detail = json.loads(result.detail_json)
    assert detail["changed"] is False


# ======================================================================
# B1-2：无授权（缺句柄）空变更 → 拒绝，无副作用
# ======================================================================

def test_empty_change_missing_grant_denied(chain):
    db, repo, scheduler = chain["db"], chain["repo"], chain["scheduler"]
    writer = chain["writer"]

    draft = {"completion": FINISHED}
    params = {"book_id": BID1, "draft": draft}
    task = repo.create(task_type="meta-edit", name="缺句柄空变更", params=params)
    repo.transition(task.task_id, TaskStatus.QUEUED, message="入队")
    scheduler.enqueue(task.task_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.FAILED)
    finally:
        scheduler.stop()

    failed = repo.get(task.task_id)
    assert failed.error_code == GrantTaskError.__name__
    assert "授权句柄" in (failed.error_message or "")
    assert _title(db, BID1) == TITLE_BID1
    assert _records(writer, BID1) == []


# ======================================================================
# B1-3：伪造 / 替换 grant_id 空变更 → 拒绝，无副作用
# ======================================================================

def test_empty_change_forged_grant_denied(chain):
    db, repo, scheduler = chain["db"], chain["repo"], chain["scheduler"]
    grant_service, writer = chain["grant_service"], chain["writer"]

    draft = {"completion": FINISHED}
    params = {"book_id": BID1, "draft": draft}
    task, pending = _register(chain, book_id=BID1, draft=draft, params=params)
    # 签发后用不存在的伪造句柄替换任务上下文。
    grant_service.confirm(pending.grant_id)
    repo.attach_grant_ref(task.task_id, uuid.uuid4().hex)
    repo.transition(task.task_id, TaskStatus.QUEUED, message="伪造入队")
    scheduler.enqueue(task.task_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.FAILED)
    finally:
        scheduler.stop()

    failed = repo.get(task.task_id)
    assert failed.error_code != ""
    assert _title(db, BID1) == TITLE_BID1
    assert _records(writer, BID1) == []


# ======================================================================
# B1-4：已撤销授权空变更 → 拒绝，无副作用
# ======================================================================

def test_empty_change_revoked_grant_denied(chain):
    db, repo, scheduler = chain["db"], chain["repo"], chain["scheduler"]
    grant_service, writer = chain["grant_service"], chain["writer"]

    draft = {"completion": FINISHED}
    params = {"book_id": BID1, "draft": draft}
    task, pending = _register(chain, book_id=BID1, draft=draft, params=params)
    issued = grant_service.confirm(pending.grant_id)
    grant_service.revoke(issued.grant_id, "测试撤销")
    repo.attach_grant_ref(task.task_id, issued.grant_id)
    repo.transition(task.task_id, TaskStatus.QUEUED, message="撤销后入队")
    scheduler.enqueue(task.task_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.FAILED)
    finally:
        scheduler.stop()

    failed = repo.get(task.task_id)
    assert failed.error_code == GrantTaskError.__name__
    assert "不可执行" in (failed.error_message or "")
    assert _title(db, BID1) == TITLE_BID1
    assert _records(writer, BID1) == []

    grant = grant_service.get(issued.grant_id)
    assert grant.status == "revoked"


# ======================================================================
# B1-5：参数摘要漂移空变更 → 拒绝，无副作用
# ======================================================================

def test_empty_change_param_drift_denied(chain):
    db, repo = chain["db"], chain["repo"]
    grant_service, scheduler, writer = chain["grant_service"], chain["scheduler"], chain["writer"]

    draft_a = {"completion": FINISHED}
    params = {"book_id": BID1, "draft": draft_a}
    task, pending = _register(chain, book_id=BID1, draft=draft_a, params=params)

    # 落库后篡改任务参数草稿；授权摘要仍按 draft_a 固化。
    with db.session() as s:
        row = s.get(TaskRecord, task.task_id)
        stored = json.loads(row.params_json)
        stored["draft"] = {"title": "参数漂移标题"}
        row.params_json = json.dumps(stored, ensure_ascii=False)

    chain["grant_tasks"].confirm_and_enqueue(pending.grant_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.FAILED)
    finally:
        scheduler.stop()

    failed = repo.get(task.task_id)
    assert failed.error_code != ""
    assert _title(db, BID1) == TITLE_BID1
    assert _completion(db, BID1) == FINISHED
    assert _records(writer, BID1) == []

    grant = grant_service.get(pending.grant_id)
    assert grant.status != "consumed"


# ======================================================================
# B1-6：服务层只读核验直调：有效绑定通过；撤销绑定被 verify_grant_only 拒绝
# ======================================================================

def test_verify_grant_only_accepts_valid_rejects_revoked(chain):
    db = chain["db"]
    grant_service, entry, writer = chain["grant_service"], chain["entry"], chain["writer"]
    grant_tasks, repo = chain["grant_tasks"], chain["repo"]

    draft = {"completion": FINISHED}
    params = {"book_id": BID1, "draft": draft}
    task, pending = _register(chain, book_id=BID1, draft=draft, params=params)
    grant_tasks.confirm_and_enqueue(pending.grant_id)

    binding = grant_tasks.resolve_binding(
        repo.get(task.task_id),
        object_provider=lambda _t: [GrantObject(book_id=BID1)],
    )
    # 有效绑定：只读核验通过（返回 None），不占用授权。
    from ncm2.security.permit import OperationKind
    assert entry.verify_grant_only(OperationKind.METADATA_WRITE, binding) is None
    assert grant_service.get(pending.grant_id).status == "issued"

    # 撤销后同一绑定：只读核验拒绝。
    grant_service.revoke(pending.grant_id, "测试撤销")
    denied = entry.verify_grant_only(OperationKind.METADATA_WRITE, binding)
    assert denied is not None and not denied.ok
    assert _records(writer, BID1) == []
