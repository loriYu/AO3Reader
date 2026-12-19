"""M6-3 进度与日志测试：统一进度 / 错误 / 快照接口、终态保护、计数校验。

隔离临时目录 + 隔离 SQLite；不接触正式库。
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.tasks import (
    TaskRepository,
    TaskScheduler,
    TaskStatus,
    TerminalTaskError,
)


def _repo(tmp_path: Path) -> TaskRepository:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    return TaskRepository(db)


def _wait_status(repo: TaskRepository, task_id: str, status: TaskStatus,
                 timeout: float = 3.0) -> None:
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if repo.get(task_id).status == status.value:
            return
        time.sleep(0.01)
    raise AssertionError(f"未进入 {status.value}")


def test_update_progress_and_snapshot(tmp_path: Path):
    repo = _repo(tmp_path)
    task = repo.create(task_type="x", name="进度")
    repo.transition(task.task_id, TaskStatus.QUEUED)
    repo.transition(task.task_id, TaskStatus.RUNNING)

    repo.update_progress(
        task.task_id, stage="scan", done=3, total=10,
        message="扫描中", log_message="扫描到 3 条",
    )
    snap = repo.progress_snapshot(task.task_id)
    assert snap["stage"] == "scan"
    assert snap["progress_done"] == 3
    assert snap["progress_total"] == 10
    assert snap["message"] == "扫描中"
    assert snap["status"] == TaskStatus.RUNNING.value

    logs = repo.logs(task.task_id)
    assert len(logs) == 1
    assert logs[0].message == "扫描到 3 条"
    assert logs[0].stage == "scan"


def test_terminal_task_rejects_progress_update(tmp_path: Path):
    repo = _repo(tmp_path)
    task = repo.create(task_type="x", name="终态")
    repo.transition(task.task_id, TaskStatus.QUEUED)
    repo.transition(task.task_id, TaskStatus.RUNNING)
    repo.transition(task.task_id, TaskStatus.SUCCEEDED)

    with pytest.raises(TerminalTaskError):
        repo.update_progress(task.task_id, done=1, total=2)


def test_progress_count_validation(tmp_path: Path):
    repo = _repo(tmp_path)
    task = repo.create(task_type="x", name="计数")
    with pytest.raises(ValueError):
        repo.update_progress(task.task_id, done=-1)
    with pytest.raises(ValueError):
        repo.update_progress(task.task_id, total=-1)
    with pytest.raises(ValueError):
        repo.update_progress(task.task_id, done=5, total=3)


def test_record_failure_writes_error_and_result(tmp_path: Path):
    repo = _repo(tmp_path)
    task = repo.create(task_type="x", name="失败")
    repo.transition(task.task_id, TaskStatus.QUEUED)
    repo.transition(task.task_id, TaskStatus.RUNNING)

    result = repo.record_failure(task.task_id, code="E_IO", message="写入失败", detail={"n": 1})
    failed = repo.get(task.task_id)
    assert failed.status == TaskStatus.FAILED.value
    assert failed.error_code == "E_IO"
    assert failed.error_message == "写入失败"
    assert result.outcome == "failed"
    snap = repo.progress_snapshot(task.task_id)
    assert snap["error_code"] == "E_IO"
    assert snap["outcome"] == "failed"


def test_handler_updates_progress_through_repo(tmp_path: Path):
    repo = _repo(tmp_path)
    seen = {}

    def handler(task, entry):
        repo.update_progress(task.task_id, stage="write", done=2, total=2, message="写完")
        seen["stage"] = repo.progress_snapshot(task.task_id)["stage"]
        return {"summary": "完成"}

    sched = TaskScheduler(repo, max_concurrent=1)
    sched.register("p", handler)
    sched.start()
    try:
        task = sched.submit(task_type="p", name="调度进度")
        _wait_status(repo, task.task_id, TaskStatus.SUCCEEDED)
        snap = repo.progress_snapshot(task.task_id)
        assert snap["progress_done"] == 2
        assert snap["progress_total"] == 2
        assert snap["result_summary"] == "完成"
        assert seen["stage"] == "write"
    finally:
        sched.stop()


def test_progress_snapshot_empty_result(tmp_path: Path):
    repo = _repo(tmp_path)
    task = repo.create(task_type="x", name="快照")
    snap = repo.progress_snapshot(task.task_id)
    assert snap["outcome"] is None
    assert snap["error_code"] == ""
    assert snap["progress_done"] == 0
