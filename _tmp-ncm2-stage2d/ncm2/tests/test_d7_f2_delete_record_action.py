"""F 段 · UV-6 后台入口行为核查：``TaskActionService.delete_record`` 隔离补测。

背景：同层 ``cancel`` / ``retry_failed`` / ``clear_finished`` / ``detail`` 既有
``test_b2_task_action.py`` 覆盖；单条记录清理 ``delete_record`` 此前零用例。本文件沿用
既有隔离夹具与口径，固化该入口的通过 / 拒绝 / 审计 fail-closed 行为，不新增业务实现。

口径（与 ``action_service.py`` 现状一致）：

- 仅已结束记录可删除；未结束 / 待恢复记录在开审计意图之前即拒绝，不产生审计意图；
- 已结束删除走既有审计门禁：审计未装配 / 意图未持久化 / STARTED 未持久化均在副作用前
  fail-closed；成功闭环意图落库 ``success`` / ``recorded``；
- 清理只删除任务主表及其事件 / 日志 / 结果，不触碰书库文件或正文；
- 隔离库 / tmp_path / offscreen；不连真实云端，不持真实凭据，不执行真实上传 / 下载 /
  删除 / 覆盖 / 迁移。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.library.orm import AuditIntentRow
from ncm2.security.audit_service import AuditService
from ncm2.tasks import (
    TaskActionDeniedError,
    TaskActionService,
    TaskNotFoundError,
    TaskRepository,
    TaskScheduler,
    TaskStatus,
)


def _services(tmp_path: Path, audit="default"):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    repo = TaskRepository(db)
    sched = TaskScheduler(repo)
    audit_svc = AuditService(db) if audit == "default" else audit
    svc = TaskActionService(repo, sched, audit=audit_svc)
    return db, repo, sched, svc


def _make_succeeded(repo: TaskRepository) -> str:
    rec = repo.create(task_type="echo", name="成功任务")
    repo.transition(rec.task_id, TaskStatus.QUEUED)
    repo.transition(rec.task_id, TaskStatus.RUNNING)
    repo.finalize(rec.task_id, TaskStatus.SUCCEEDED, "success", "完成")
    return rec.task_id


def _make_active(repo: TaskRepository) -> str:
    rec = repo.create(task_type="echo", name="进行中任务")
    repo.transition(rec.task_id, TaskStatus.QUEUED)
    return rec.task_id


def test_delete_record_removes_finished_record_and_closes_audit(tmp_path: Path):
    db, repo, _, svc = _services(tmp_path)
    finished_id = _make_succeeded(repo)
    active_id = _make_active(repo)

    res = svc.delete_record(finished_id)
    assert res["ok"] is True

    # 已结束记录及其子表行已删除；未结束记录保留。
    with pytest.raises(TaskNotFoundError):
        repo.get(finished_id)
    assert repo.get(active_id).status == TaskStatus.QUEUED.value

    # 审计意图闭环落库：success / recorded，未遗留 STARTED。
    with db.session() as s:
        intents = list(
            s.query(AuditIntentRow).filter_by(action="task_delete_record").all()
        )
    assert len(intents) == 1
    intent = intents[0]
    assert intent.outcome == "success"
    assert intent.status == "recorded"
    assert intent.audit_state == "recorded"
    assert intent.event_id


def test_delete_record_active_denied_keeps_record(tmp_path: Path):
    db, repo, _, svc = _services(tmp_path)
    active_id = _make_active(repo)

    with pytest.raises(TaskActionDeniedError):
        svc.delete_record(active_id)

    # 未结束记录保留，未被删除。
    assert repo.get(active_id).status == TaskStatus.QUEUED.value
    # 按 service 口径：未结束拒绝在开审计意图之前，不产生 task_delete_record 意图。
    with db.session() as s:
        intents = list(
            s.query(AuditIntentRow).filter_by(action="task_delete_record").all()
        )
    assert intents == []


def test_delete_record_audit_missing_fail_closed(tmp_path: Path):
    db, repo, _, svc = _services(tmp_path, audit=None)
    finished_id = _make_succeeded(repo)

    with pytest.raises(TaskActionDeniedError):
        svc.delete_record(finished_id)

    # 审计未装配：副作用未发生，记录保留。
    assert repo.get(finished_id).status == TaskStatus.SUCCEEDED.value

    # 无审计意图残留（未持久化门禁即阻断）。
    with db.session() as s:
        intents = list(
            s.query(AuditIntentRow).filter_by(action="task_delete_record").all()
        )
    assert intents == []


def test_delete_record_empty_id_rejected(tmp_path: Path):
    _, repo, _, svc = _services(tmp_path)
    with pytest.raises(ValueError):
        svc.delete_record("")
