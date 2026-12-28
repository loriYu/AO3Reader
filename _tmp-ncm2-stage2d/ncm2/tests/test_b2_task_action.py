"""B2-a 任务中心本地动作闭环测试（隔离库，不连云端 / 正式资料）。

覆盖：取消排队 / 进行中任务、失败任务重试入队、成功任务拒绝重试、清理已结束记录、
详情只读与脱敏、审计 fail-closed。重试只从 FAILED 发起；清理记录不触碰书库文件。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.security.audit_service import AuditService
from ncm2.tasks import (
    TaskActionDeniedError,
    TaskActionService,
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


def _make_failed(repo: TaskRepository, params: dict | None = None) -> str:
    rec = repo.create(task_type="echo", name="失败任务", params=params or {"k": 1})
    repo.record_failure(rec.task_id, code="Boom", message="读取失败 token=abc123")
    return rec.task_id


def _make_succeeded(repo: TaskRepository) -> str:
    rec = repo.create(task_type="echo", name="成功任务")
    repo.transition(rec.task_id, TaskStatus.QUEUED)
    repo.transition(rec.task_id, TaskStatus.RUNNING)
    repo.finalize(rec.task_id, TaskStatus.SUCCEEDED, "success", "完成")
    return rec.task_id


def test_cancel_pending_task_opens_audit_and_marks_requested(tmp_path: Path):
    db, repo, _, svc = _services(tmp_path)
    rec = repo.create(task_type="echo", name="待取消")
    res = svc.cancel(rec.task_id)
    assert res["ok"] is True
    assert repo.get(rec.task_id).status == TaskStatus.CANCEL_REQUESTED.value


def test_retry_failed_registers_new_task_and_keeps_history(tmp_path: Path):
    db, repo, sched, svc = _services(tmp_path)
    old_id = _make_failed(repo, {"k": 7})

    res = svc.retry_failed(old_id)
    assert res["ok"] is True
    new_id = res["new_task_id"]
    assert new_id != old_id

    old = repo.get(old_id)
    new = repo.get(new_id)
    assert old.status == TaskStatus.FAILED.value  # 历史失败记录保留
    assert new.task_type == "echo"
    assert TaskRepository.params(new) == {"k": 7}
    # 新任务不继承旧授权句柄。
    assert "grant_id" not in TaskRepository.context(new)


def test_retry_succeeded_is_denied_no_side_effect(tmp_path: Path):
    db, repo, _, svc = _services(tmp_path)
    ok_id = _make_succeeded(repo)
    with pytest.raises(TaskActionDeniedError):
        svc.retry_failed(ok_id)
    # 成功任务仍在，未产生新任务。
    assert repo.get(ok_id).status == TaskStatus.SUCCEEDED.value
    assert len(repo.list()) == 1


def test_clear_finished_keeps_active_and_deletes_records_only(tmp_path: Path):
    db, repo, _, svc = _services(tmp_path)
    failed_id = _make_failed(repo)
    ok_id = _make_succeeded(repo)
    active = repo.create(task_type="echo", name="进行中")
    repo.transition(active.task_id, TaskStatus.QUEUED)

    res = svc.clear_finished()
    assert res["removed"] == 2
    assert repo.get(active.task_id).status == TaskStatus.QUEUED.value
    # 已结束记录及其事件 / 日志 / 结果已删除。
    for gone in (failed_id, ok_id):
        with pytest.raises(Exception):
            repo.get(gone)


def test_detail_readonly_and_masks_token(tmp_path: Path):
    db, repo, _, svc = _services(tmp_path)
    tid = _make_failed(repo)
    detail = svc.detail(tid)
    assert detail["task_id"] == tid
    assert detail["status"] == TaskStatus.FAILED.value
    assert "<redacted>" in detail["error_message"]
    assert "abc123" not in detail["error_message"]
    assert isinstance(detail["events"], list) and detail["events"]


def test_audit_missing_fails_closed_without_side_effect(tmp_path: Path):
    _, repo, _, svc = _services(tmp_path, audit=None)
    rec = repo.create(task_type="echo", name="无审计")
    with pytest.raises(TaskActionDeniedError):
        svc.cancel(rec.task_id)
    assert repo.get(rec.task_id).status == TaskStatus.PENDING.value

    with pytest.raises(TaskActionDeniedError):
        svc.clear_finished()


def test_execute_bumps_attempts_once(tmp_path: Path):
    _, repo, sched, _ = _services(tmp_path)
    seen: list[str] = []

    def handler(record, entry):
        seen.append(record.task_id)
        return {"summary": "完成"}

    sched.register("echo", handler)
    rec = repo.create(task_type="echo", name="执行尝试")
    repo.transition(rec.task_id, TaskStatus.QUEUED)

    sched._execute(rec.task_id)

    assert repo.get(rec.task_id).attempts == 1
    assert seen == [rec.task_id]


def test_detail_exposes_attempts(tmp_path: Path):
    _, repo, _, svc = _services(tmp_path)
    rec = repo.create(task_type="echo", name="带尝试")
    repo.bump_attempts(rec.task_id)
    detail = svc.detail(rec.task_id)
    assert detail["attempts"] == 1


def test_goto_confirm_signal_emits(tmp_path: Path, qapp):
    from ncm2.library.tasks_reader import TaskReader
    from ncm2.ui.pages.tasks_page import TasksPage

    db, repo, _, _ = _services(tmp_path)
    repo.create(task_type="echo", name="信号任务")
    page = TasksPage(TaskReader(db))
    fired: list[bool] = []
    page.goto_confirm.connect(lambda: fired.append(True))
    page.confirm_btn.click()
    assert fired == [True]


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app
