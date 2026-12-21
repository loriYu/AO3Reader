"""D6-A · 主链审计生命周期端到端定向测试（R4 §3.1 / §3.3 / §3.4 / §8.1）。

经生产形态可信入口走真实元数据写链路，断言：

- 副作用前执行意图已可靠持久化（DB 档）；
- 执行成功落 ``EXEC_SUCCESS``，关联 task_id / grant_id / action / target；
- 意图记录闭环：``status=recorded``、``audit_state=recorded``、业务 ``outcome=success``、
  ``event_id`` 非空；业务结果与审计状态两维分别落位；
- 审计记录不含敏感凭据原文。

全程 ``tmp_path`` 隔离库与隔离目录，不连接真实云盘、不写正式库、不触碰缤纷云。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.orm import AuditIntentRow, BookRow
from ncm2.library.seed import seed_sample
from ncm2.library.writer import LibraryWriter
from ncm2.security import (
    Action,
    AuditService,
    GrantObject,
    GrantService,
    Mode,
    Outcome,
    Scope,
    SecurityContext,
    Source,
)
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.tasks import GrantedTaskService, TaskRepository, TaskScheduler

BID1 = "a10000000000000000000000000001"
TITLE_BID1 = "河上月色"
NEW_TITLE = "审计留痕·定稿标题"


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
        "db": db, "grant_service": grant_service, "entry": entry,
        "repo": repo, "writer": writer, "grant_tasks": grant_tasks,
        "audit": audit_service,
    }
    scheduler.stop()
    db.close()


def _register(chain: dict, book_id: str, draft: dict):
    return chain["grant_tasks"].register_request(
        task_type="meta-edit", name="审计留痕", params={"book_id": book_id, "draft": draft},
        action=Action.METADATA_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=[GrantObject(book_id=book_id)], target_drive="local",
        target_path=book_id, mode=Mode.HOME,
    )


def test_success_path_writes_exec_success_and_closes_intent(chain: dict):
    """成功路径：意图持久化 → 启动登记 → 结果回写，EXEC_SUCCESS 落库且意图闭环。"""
    db, writer, entry, repo, grant_tasks = (
        chain["db"], chain["writer"], chain["entry"], chain["repo"], chain["grant_tasks"],
    )
    task, pending = _register(chain, BID1, {"title": NEW_TITLE})
    grant_tasks.confirm_and_enqueue(pending.grant_id)
    binding = grant_tasks.resolve_binding(
        repo.get(task.task_id), object_provider=lambda _t: [GrantObject(book_id=BID1)],
    )

    res = writer.apply_edit(BID1, {"title": NEW_TITLE}, binding=binding)

    assert res.ok, res.reason
    with db.session() as s:
        assert s.get(BookRow, BID1).title == NEW_TITLE

    # 结果类事件：EXEC_SUCCESS，关联任务 / 授权 / 动作 / 目标。
    events = chain["audit"].list_events(task_id=task.task_id)
    success = [e for e in events if e["event_type"] == "EXEC_SUCCESS"]
    assert len(success) == 1
    event = success[0]
    assert event["grant_id"] == pending.grant_id
    assert event["task_id"] == task.task_id
    assert event["target"] == BID1
    assert event["result"] == "success"

    # 意图记录闭环：业务 outcome 与审计 state 两维分别落位。
    with db.session() as s:
        rows = list(s.query(AuditIntentRow).filter_by(task_id=task.task_id))
    assert len(rows) == 1
    intent = rows[0]
    assert intent.status == "recorded"
    assert intent.audit_state == "recorded"
    assert intent.outcome == "success"
    assert intent.event_id  # 已回链落库事件
    assert intent.medium == "db"
    assert intent.grant_id == pending.grant_id
    assert BID1 in intent.object_summary


def test_audit_record_contains_no_credential_plaintext(chain: dict):
    """审计 / 意图记录不携带凭据原文；命中敏感项以 <redacted> 占位。"""
    db, writer, repo, grant_tasks = (
        chain["db"], chain["writer"], chain["repo"], chain["grant_tasks"],
    )
    task, pending = _register(chain, BID1, {"title": "脱敏留痕"})
    grant_tasks.confirm_and_enqueue(pending.grant_id)
    binding = grant_tasks.resolve_binding(
        repo.get(task.task_id), object_provider=lambda _t: [GrantObject(book_id=BID1)],
    )

    res = writer.apply_edit(BID1, {"title": "脱敏留痕"}, binding=binding)
    assert res.ok, res.reason

    events = chain["audit"].list_events(task_id=task.task_id)
    blob = " ".join(
        f"{e['target']} {e['reason']} {e['detail_json']} {e['subject']}"
        for e in events
    )
    for secret in ("password", "token", "secret_key", "access_key"):
        assert secret not in blob.lower()
    with db.session() as s:
        intents = list(s.query(AuditIntentRow).filter_by(task_id=task.task_id))
    assert intents
    for intent in intents:
        assert "password" not in (intent.detail_json or "").lower()


def test_started_persist_failure_blocks_dispatch_no_side_effect(chain: dict):
    """A-2：STARTED 未可靠持久化即阻断分发；许可已消费不回滚，零副作用。"""
    db, writer, repo, grant_tasks, audit = (
        chain["db"], chain["writer"], chain["repo"],
        chain["grant_tasks"], chain["audit"],
    )
    task, pending = _register(chain, BID1, {"title": "阻断标题"})
    grant_tasks.confirm_and_enqueue(pending.grant_id)
    binding = grant_tasks.resolve_binding(
        repo.get(task.task_id), object_provider=lambda _t: [GrantObject(book_id=BID1)],
    )

    # 模拟 STARTED 在库 / journal 任一载体都未可靠登记成功。
    audit.mark_started = lambda *a, **k: False  # noqa: SLF001

    res = writer.apply_edit(BID1, {"title": "阻断标题"}, binding=binding)

    assert res.outcome is Outcome.FAILED, res.reason
    # 零副作用：目标资料未被改写。
    with db.session() as s:
        assert s.get(BookRow, BID1).title != "阻断标题"
    # 意图按 FAILED 回写留痕；不凭 STARTED 推断成功，也不重执行业务副作用。
    with db.session() as s:
        rows = list(s.query(AuditIntentRow).filter_by(task_id=task.task_id))
    assert rows and rows[0].outcome == "failed"
