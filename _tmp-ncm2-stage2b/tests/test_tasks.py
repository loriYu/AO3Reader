"""M6-1 任务数据模型与状态机测试。

隔离临时目录 + 隔离 SQLite；不接触正式库、不连云端。
覆盖：创建、排队启动、成功、失败、取消链路、非法转换拒绝、终态不可重入、
持久化重开、事件 / 日志 / 结果落库与查询。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.tasks import (
    InvalidTransitionError,
    TaskNotFoundError,
    TaskRepository,
    TaskStatus,
    TerminalTaskError,
)


def _repo(tmp_path: Path) -> TaskRepository:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    return TaskRepository(db)


def test_create_task_pending_with_created_event(tmp_path: Path):
    repo = _repo(tmp_path)
    task = repo.create(
        task_type="cleanup",
        name="清理测试",
        description="登记一条任务",
        params={"target": "x"},
    )
    record = repo.get(task.task_id)
    assert record.status == TaskStatus.PENDING.value
    assert record.task_type == "cleanup"
    assert repo.params(record) == {"target": "x"}

    events = repo.events(task.task_id)
    assert len(events) == 1
    assert events[0].event_type == "created"
    assert events[0].to_status == TaskStatus.PENDING.value


def test_queue_start_succeed_flow(tmp_path: Path):
    repo = _repo(tmp_path)
    task = repo.create(task_type="archive", name="归档")

    repo.transition(task.task_id, TaskStatus.QUEUED)
    repo.transition(task.task_id, TaskStatus.RUNNING)
    running = repo.get(task.task_id)
    assert running.status == TaskStatus.RUNNING.value
    assert running.started_at is not None

    repo.transition(task.task_id, TaskStatus.SUCCEEDED, message="完成")
    done = repo.get(task.task_id)
    assert done.status == TaskStatus.SUCCEEDED.value
    assert done.finished_at is not None

    repo.record_result(task.task_id, outcome="success", summary="归档完成", detail={"count": 3})
    result = repo.result(task.task_id)
    assert result is not None
    assert result.outcome == "success"
    assert repo.result(task.task_id).summary == "归档完成"


def test_failed_flow_records_failure(tmp_path: Path):
    repo = _repo(tmp_path)
    task = repo.create(task_type="upload", name="上传")
    repo.transition(task.task_id, TaskStatus.QUEUED)
    repo.transition(task.task_id, TaskStatus.RUNNING)
    repo.transition(task.task_id, TaskStatus.FAILED, message="IO 失败")
    failed = repo.get(task.task_id)
    assert failed.status == TaskStatus.FAILED.value
    assert failed.finished_at is None  # 失败未落定，待恢复判定

    repo.record_result(task.task_id, outcome="failed", summary="IO 失败", detail={"err": "e"})
    result = repo.result(task.task_id)
    assert result is not None and result.outcome == "failed"


def test_cancel_request_then_cancelled(tmp_path: Path):
    repo = _repo(tmp_path)
    task = repo.create(task_type="cleanup", name="待取消")
    repo.transition(task.task_id, TaskStatus.QUEUED)
    repo.transition(task.task_id, TaskStatus.CANCEL_REQUESTED)
    requested = repo.get(task.task_id)
    assert requested.status == TaskStatus.CANCEL_REQUESTED.value
    # 取消请求不等于已取消：不能直接当 CANCELLED 继续执行。

    repo.transition(task.task_id, TaskStatus.CANCELLED, message="已取消")
    cancelled = repo.get(task.task_id)
    assert cancelled.status == TaskStatus.CANCELLED.value
    assert cancelled.finished_at is not None


def test_illegal_transition_rejected(tmp_path: Path):
    repo = _repo(tmp_path)
    task = repo.create(task_type="x", name="非法转换")

    # PENDING 不能直接启动；PENDING 不能直接成功。
    with pytest.raises(InvalidTransitionError):
        repo.transition(task.task_id, TaskStatus.RUNNING)
    with pytest.raises(InvalidTransitionError):
        repo.transition(task.task_id, TaskStatus.SUCCEEDED)

    # 已在 RUNNING 不能退回 QUEUED。
    repo.transition(task.task_id, TaskStatus.QUEUED)
    repo.transition(task.task_id, TaskStatus.RUNNING)
    with pytest.raises(InvalidTransitionError):
        repo.transition(task.task_id, TaskStatus.QUEUED)


def test_terminal_task_cannot_reenter(tmp_path: Path):
    repo = _repo(tmp_path)
    task = repo.create(task_type="x", name="终态")
    repo.transition(task.task_id, TaskStatus.QUEUED)
    repo.transition(task.task_id, TaskStatus.RUNNING)
    repo.transition(task.task_id, TaskStatus.SUCCEEDED)

    with pytest.raises(TerminalTaskError):
        repo.transition(task.task_id, TaskStatus.QUEUED)
    with pytest.raises(TerminalTaskError):
        repo.transition(task.task_id, TaskStatus.RUNNING)

    # 取消终态同样不可重入。
    other = repo.create(task_type="x", name="取消终态")
    repo.transition(other.task_id, TaskStatus.CANCEL_REQUESTED)
    repo.transition(other.task_id, TaskStatus.CANCELLED)
    with pytest.raises(TerminalTaskError):
        repo.transition(other.task_id, TaskStatus.RUNNING)


def test_task_not_found(tmp_path: Path):
    repo = _repo(tmp_path)
    with pytest.raises(TaskNotFoundError):
        repo.get("no-such-id")
    with pytest.raises(TaskNotFoundError):
        repo.transition("no-such-id", TaskStatus.RUNNING)


def test_logs_and_events_persist_across_reopen(tmp_path: Path):
    path = tmp_path / "ncm2.db"
    db1 = Database(path)
    db1.create_all()
    repo1 = TaskRepository(db1)
    task = repo1.create(task_type="x", name="持久化")
    repo1.add_log(task.task_id, level="info", stage="start", message="开始")
    repo1.transition(task.task_id, TaskStatus.QUEUED)
    db1.close()

    db2 = Database(path)
    repo2 = TaskRepository(db2)
    record = repo2.get(task.task_id)
    assert record.status == TaskStatus.QUEUED.value
    assert len(repo2.events(task.task_id)) == 2  # created + queued
    assert len(repo2.logs(task.task_id)) == 1
    assert repo2.logs(task.task_id)[0].message == "开始"
    db2.close()


def test_list_filter_by_status_and_type(tmp_path: Path):
    repo = _repo(tmp_path)
    a = repo.create(task_type="cleanup", name="A")
    b = repo.create(task_type="upload", name="B")
    repo.transition(a.task_id, TaskStatus.QUEUED)

    queued = repo.list(status=TaskStatus.QUEUED)
    assert [t.task_id for t in queued] == [a.task_id]

    cleanup = repo.list(task_type="cleanup")
    assert [t.task_id for t in cleanup] == [a.task_id]
    assert repo.list(status=TaskStatus.SUCCEEDED) == []
    assert b.task_id in [t.task_id for t in repo.list()]


def test_interrupted_can_recover(tmp_path: Path):
    repo = _repo(tmp_path)
    task = repo.create(task_type="x", name="中断恢复")
    repo.transition(task.task_id, TaskStatus.QUEUED)
    repo.transition(task.task_id, TaskStatus.RUNNING)
    repo.transition(task.task_id, TaskStatus.INTERRUPTED)

    interrupted = repo.get(task.task_id)
    assert interrupted.status == TaskStatus.INTERRUPTED.value
    assert interrupted.finished_at is None

    repo.transition(task.task_id, TaskStatus.RECOVERING)
    assert repo.get(task.task_id).status == TaskStatus.RECOVERING.value
    repo.transition(task.task_id, TaskStatus.SUCCEEDED)
    assert repo.get(task.task_id).status == TaskStatus.SUCCEEDED.value
