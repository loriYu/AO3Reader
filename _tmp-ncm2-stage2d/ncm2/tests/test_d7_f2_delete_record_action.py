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

import types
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
from ncm2.tasks.models import TaskEvent, TaskLog, TaskResult


def _child_count(s, model, task_id: str) -> int:
    """统计某任务在指定子表（事件 / 日志 / 结果）的行数。"""
    return s.query(model).filter_by(task_id=task_id).count()


class _FakeAudit:
    """受控 stub 审计：隔离构造意图持久化 / STARTED 失败两种 fail-closed 分支。

    不连真实审计外部系统；只记录调用次数，返回预置的持久化 / 启动校验结果。
    """

    def __init__(self, *, persisted: bool = True, started_ok: bool = True) -> None:
        self._persisted = persisted
        self._started_ok = started_ok
        self.begin_calls = 0
        self.mark_started_calls = 0
        self.complete_calls = 0

    def begin_intent(self, **kwargs):
        self.begin_calls += 1
        return types.SimpleNamespace(
            persisted=self._persisted,
            intent_id="stub-intent" if self._persisted else "",
            medium="stub",
            audit_state="missing",
        )

    def mark_started(self, intent_id: str, **kwargs) -> bool:
        self.mark_started_calls += 1
        return self._started_ok

    def complete_intent(self, intent_id: str, outcome, reason: str = "") -> str:
        self.complete_calls += 1
        return "recorded"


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
    # 显式补一条日志，确保事件 / 日志 / 结果三种子表在删除前均有行。
    repo.add_log(finished_id, level="info", stage="done", message="终态日志")
    repo.add_log(active_id, level="info", stage="queue", message="排队日志")

    # 删除前：两条任务主记录与各自子表行均在位。
    with db.session() as s:
        assert _child_count(s, TaskEvent, finished_id) >= 1
        assert _child_count(s, TaskLog, finished_id) >= 1
        assert _child_count(s, TaskResult, finished_id) >= 1
        assert _child_count(s, TaskEvent, active_id) >= 1
        assert _child_count(s, TaskLog, active_id) >= 1

    res = svc.delete_record(finished_id)
    assert res["ok"] is True

    # 已结束记录及事件 / 日志 / 结果三种子表行均已删除；未结束记录及其子表行保留。
    with pytest.raises(TaskNotFoundError):
        repo.get(finished_id)
    assert repo.get(active_id).status == TaskStatus.QUEUED.value

    with db.session() as s:
        assert _child_count(s, TaskEvent, finished_id) == 0
        assert _child_count(s, TaskLog, finished_id) == 0
        assert _child_count(s, TaskResult, finished_id) == 0
        # 另一条未结束任务的数据未被触碰。
        assert _child_count(s, TaskEvent, active_id) >= 1
        assert _child_count(s, TaskLog, active_id) >= 1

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


def _snapshot_children(db, task_id: str) -> dict[str, int]:
    with db.session() as s:
        return {
            "event": _child_count(s, TaskEvent, task_id),
            "log": _child_count(s, TaskLog, task_id),
            "result": _child_count(s, TaskResult, task_id),
        }


def test_delete_record_intent_persisted_false_fail_closed(tmp_path: Path):
    audit = _FakeAudit(persisted=False, started_ok=False)
    db, repo, _, svc = _services(tmp_path, audit=audit)
    finished_id = _make_succeeded(repo)
    repo.add_log(finished_id, level="info", stage="done", message="终态日志")

    before = _snapshot_children(db, finished_id)
    assert before["event"] >= 1 and before["log"] >= 1 and before["result"] >= 1

    with pytest.raises(TaskActionDeniedError):
        svc.delete_record(finished_id)

    # 意图未持久化：副作用未发生，主记录与三种子表保持原样。
    assert repo.get(finished_id).status == TaskStatus.SUCCEEDED.value
    assert _snapshot_children(db, finished_id) == before
    # 持久化门禁即阻断，未进入启动 / 闭环环节。
    assert audit.begin_calls == 1
    assert audit.mark_started_calls == 0
    assert audit.complete_calls == 0


def test_delete_record_mark_started_false_fail_closed(tmp_path: Path):
    audit = _FakeAudit(persisted=True, started_ok=False)
    db, repo, _, svc = _services(tmp_path, audit=audit)
    finished_id = _make_succeeded(repo)
    repo.add_log(finished_id, level="info", stage="done", message="终态日志")

    before = _snapshot_children(db, finished_id)
    assert before["event"] >= 1 and before["log"] >= 1 and before["result"] >= 1

    with pytest.raises(TaskActionDeniedError):
        svc.delete_record(finished_id)

    # STARTED 未持久化：副作用未发生，主记录与三种子表保持原样。
    assert repo.get(finished_id).status == TaskStatus.SUCCEEDED.value
    assert _snapshot_children(db, finished_id) == before
    # 已开意图但启动校验失败，不进入闭环。
    assert audit.begin_calls == 1
    assert audit.mark_started_calls == 1
    assert audit.complete_calls == 0
