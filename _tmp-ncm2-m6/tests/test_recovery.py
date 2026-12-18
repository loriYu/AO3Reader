"""M6-4 异常恢复测试：重启识别、中断保护、待核验与显式重试。

隔离临时目录 + 隔离 SQLite；不接触正式库。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.tasks import (
    InvalidTransitionError,
    TaskRecovery,
    TaskRepository,
    TaskStatus,
)


def _repo(tmp_path: Path) -> TaskRepository:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    return TaskRepository(db)


def _make(repo: TaskRepository, status: TaskStatus) -> str:
    task = repo.create(task_type="x", name="恢复")
    if status is TaskStatus.PENDING:
        return task.task_id
    repo.transition(task.task_id, TaskStatus.QUEUED)
    if status is TaskStatus.QUEUED:
        return task.task_id
    repo.transition(task.task_id, TaskStatus.RUNNING)
    if status is TaskStatus.RUNNING:
        return task.task_id
    repo.transition(task.task_id, TaskStatus.CANCEL_REQUESTED)
    return task.task_id


def test_pending_requeued_on_restart(tmp_path: Path):
    repo = _repo(tmp_path)
    pending = _make(repo, TaskStatus.PENDING)
    queued = _make(repo, TaskStatus.QUEUED)

    recovery = TaskRecovery(repo)
    counts = recovery.reconcile_on_start()

    assert repo.get(pending).status == TaskStatus.QUEUED.value
    assert repo.get(queued).status == TaskStatus.QUEUED.value
    assert counts["requeued"] == 2


def test_running_interrupted_not_replayed(tmp_path: Path):
    repo = _repo(tmp_path)
    running = _make(repo, TaskStatus.RUNNING)

    recovery = TaskRecovery(repo)
    counts = recovery.reconcile_on_start()

    interrupted = repo.get(running)
    assert interrupted.status == TaskStatus.INTERRUPTED.value
    assert interrupted.message == "异常退出，执行结果待核验"
    # 不确定结果不自动重放：不回到 QUEUED，也不是 SUCCEEDED。
    assert interrupted.status not in (TaskStatus.QUEUED.value, TaskStatus.SUCCEEDED.value)
    assert counts["interrupted"] == 1
    # 待核验列表包含该任务。
    assert any(r.task_id == running for r in recovery.list_needing_review())


def test_cancel_requested_interrupted(tmp_path: Path):
    repo = _repo(tmp_path)
    cancel = _make(repo, TaskStatus.CANCEL_REQUESTED)

    recovery = TaskRecovery(repo)
    recovery.reconcile_on_start()

    assert repo.get(cancel).status == TaskStatus.INTERRUPTED.value


def test_terminal_tasks_untouched(tmp_path: Path):
    repo = _repo(tmp_path)
    done = repo.create(task_type="x", name="已完成")
    repo.transition(done.task_id, TaskStatus.QUEUED)
    repo.transition(done.task_id, TaskStatus.RUNNING)
    repo.transition(done.task_id, TaskStatus.SUCCEEDED)

    cancelled = repo.create(task_type="x", name="已取消")
    repo.transition(cancelled.task_id, TaskStatus.QUEUED)
    repo.transition(cancelled.task_id, TaskStatus.CANCEL_REQUESTED)
    repo.transition(cancelled.task_id, TaskStatus.CANCELLED)

    recovery = TaskRecovery(repo)
    counts = recovery.reconcile_on_start()

    assert repo.get(done.task_id).status == TaskStatus.SUCCEEDED.value
    assert repo.get(cancelled.task_id).status == TaskStatus.CANCELLED.value
    assert counts["terminal"] == 0
    # 终态不在待核验列表。
    assert all(r.task_id not in (done.task_id, cancelled.task_id)
               for r in recovery.list_needing_review())


def test_interrupted_not_auto_requeued(tmp_path: Path):
    repo = _repo(tmp_path)
    running = _make(repo, TaskStatus.RUNNING)
    recovery = TaskRecovery(repo)

    recovery.reconcile_on_start()
    # 第二次扫描：已在待核验态，不自动转回队列。
    counts = recovery.reconcile_on_start()

    assert repo.get(running).status == TaskStatus.INTERRUPTED.value
    assert counts["interrupted"] == 0
    assert counts["reviewed"] == 1


def test_requeue_after_review_explicit(tmp_path: Path):
    repo = _repo(tmp_path)
    running = _make(repo, TaskStatus.RUNNING)
    recovery = TaskRecovery(repo)
    recovery.reconcile_on_start()

    back = recovery.requeue_for_review(running)
    assert back.status == TaskStatus.QUEUED.value

    # 非待核验态不能重新排队。
    queued = _make(repo, TaskStatus.QUEUED)
    with pytest.raises(InvalidTransitionError):
        recovery.requeue_for_review(queued)


def test_requeue_pending_disabled(tmp_path: Path):
    repo = _repo(tmp_path)
    pending = _make(repo, TaskStatus.PENDING)

    recovery = TaskRecovery(repo)
    recovery.reconcile_on_start(requeue_pending=False)

    assert repo.get(pending).status == TaskStatus.PENDING.value
