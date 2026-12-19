"""批次 B 复核整改 P1-2：M6 重启恢复运行时接线集成测试。

复核缺口：应用启动未调 reconcile；调度器不从 DB 回填 QUEUED 到内存队列；
显式重排只改状态不入队；handler 注册晚于调度器启动。本批接通：先注册 handler，
启动时恢复检查，QUEUED 任务重新装入内存队列并实际执行；中断任务不自动重放；
恢复读原始 params_json，不重新生成预览或快照。

测试以「同一隔离库文件、重建 Database / 仓储 / 调度器」模拟应用重启；隔离临时
目录 + 隔离 SQLite，不触正式库与云端。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.tasks import (
    InvalidTransitionError,
    TaskRecovery,
    TaskRepository,
    TaskScheduler,
    TaskStatus,
)


def _wait_status(repo: TaskRepository, task_id: str, status: TaskStatus,
                 timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if repo.get(task_id).status == status.value:
            return
        time.sleep(0.01)
    raise AssertionError(f"任务 {task_id} 未在 {timeout}s 内进入 {status.value}")


def _wait_handler(calls: list, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if calls:
            return
        time.sleep(0.01)
    raise AssertionError("handler 未被调用")


def _make_queued(repo: TaskRepository, params: dict, task_type: str = "batch-metadata") -> str:
    record = repo.create(task_type=task_type, name="重启恢复样例", params=params)
    repo.transition(record.task_id, TaskStatus.QUEUED, message="进入执行队列")
    return record.task_id


def _make_running(repo: TaskRepository) -> str:
    record = repo.create(task_type="batch-metadata", name="执行中中断样例")
    repo.transition(record.task_id, TaskStatus.QUEUED)
    repo.transition(record.task_id, TaskStatus.RUNNING)
    return record.task_id


def test_queued_task_reloaded_after_restart_and_executed(tmp_path: Path):
    """持久化 → 恢复 → 重新入队 → handler 执行完整链路（模拟真实重启）。"""
    db_path = tmp_path / "ncm2.db"

    # 第一实例：登记一个 QUEUED 任务（异常退出前尚未执行），带原始确认参数与快照。
    params = {
        "ids": ["book-b"],
        "op": "batch_completion",
        "draft": {"completion": "已完结"},
        "scope": {"book-b": "2026-12-18T00:00:00+00:00"},
    }
    db1 = Database(db_path)
    db1.create_all()
    repo1 = TaskRepository(db1)
    task_id = _make_queued(repo1, params)
    db1.close()

    # 模拟重启：重建连接 / 仓储 / 调度器；先注册 handler，再恢复、回填、启动。
    db2 = Database(db_path)
    repo2 = TaskRepository(db2)
    scheduler = TaskScheduler(repo2, max_concurrent=2)
    calls: list[dict] = []

    def handler(task, entry):
        calls.append({"task_id": task.task_id, "params": TaskRepository.params(task)})
        return {"summary": "重启后执行完成"}

    scheduler.register("batch-metadata", handler)

    recovery = TaskRecovery(repo2)
    counts = recovery.reconcile_on_start()
    loaded = scheduler.restore_pending()
    scheduler.start()
    try:
        _wait_status(repo2, task_id, TaskStatus.SUCCEEDED)
        _wait_handler(calls)

        assert loaded == 1
        assert counts["requeued"] == 1
        assert len(calls) == 1
        # 恢复后任务使用原始确认参数与快照，未重新生成预览 / 快照。
        assert calls[0]["params"] == params
        assert calls[0]["params"]["scope"] == params["scope"]
    finally:
        scheduler.stop()
    db2.close()


def test_interrupted_tasks_not_replayed_after_restart(tmp_path: Path):
    """RUNNING / CANCEL_REQUESTED 转 INTERRUPTED，禁止自动重放、不重新入队。"""
    db_path = tmp_path / "ncm2.db"
    db1 = Database(db_path)
    db1.create_all()
    repo1 = TaskRepository(db1)
    running = _make_running(repo1)
    cancel = repo1.create(task_type="batch-metadata", name="取消请求样例")
    repo1.transition(cancel.task_id, TaskStatus.QUEUED)
    repo1.transition(cancel.task_id, TaskStatus.RUNNING)
    repo1.transition(cancel.task_id, TaskStatus.CANCEL_REQUESTED)
    db1.close()

    db2 = Database(db_path)
    repo2 = TaskRepository(db2)
    scheduler = TaskScheduler(repo2, max_concurrent=2)
    calls: list[str] = []

    def handler(task, entry):
        calls.append(task.task_id)
        return {"summary": "x"}

    scheduler.register("batch-metadata", handler)
    TaskRecovery(repo2).reconcile_on_start()
    loaded = scheduler.restore_pending()
    scheduler.start()
    try:
        time.sleep(0.15)  # 观察窗口：中断任务不应被调度执行。
        assert repo2.get(running).status == TaskStatus.INTERRUPTED.value
        assert repo2.get(cancel.task_id).status == TaskStatus.INTERRUPTED.value
        assert loaded == 0
        assert calls == []
    finally:
        scheduler.stop()
    db2.close()


def test_explicit_requeue_after_review_enters_queue_and_runs(tmp_path: Path):
    """显式核验后重排：转 QUEUED 后实际入内存队列并被调度执行。"""
    db_path = tmp_path / "ncm2.db"
    db1 = Database(db_path)
    db1.create_all()
    repo1 = TaskRepository(db1)
    task_id = _make_running(repo1)
    db1.close()

    db2 = Database(db_path)
    repo2 = TaskRepository(db2)
    scheduler = TaskScheduler(repo2, max_concurrent=2)
    calls: list[str] = []

    def handler(task, entry):
        calls.append(task.task_id)
        return {"summary": "核验后重试完成"}

    scheduler.register("batch-metadata", handler)

    recovery = TaskRecovery(repo2)
    recovery.reconcile_on_start()
    assert repo2.get(task_id).status == TaskStatus.INTERRUPTED.value

    # 显式核验通过后统一重排：核验 + 状态转换 + 入队一步完成（统一调度接口）。
    scheduler.requeue_and_schedule(task_id, recovery)
    assert repo2.get(task_id).status == TaskStatus.QUEUED.value
    scheduler.start()
    try:
        _wait_status(repo2, task_id, TaskStatus.SUCCEEDED)
        _wait_handler(calls)
        assert calls == [task_id]
    finally:
        scheduler.stop()
    db2.close()


def test_unified_requeue_rejects_non_review_state(tmp_path: Path):
    """统一重排接口：非待核验态任务被 recovery 拒绝，且不装入内存队列。"""
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    repo = TaskRepository(db)
    record = repo.create(task_type="batch-metadata", name="已在队列")
    repo.transition(record.task_id, TaskStatus.QUEUED)

    scheduler = TaskScheduler(repo)
    recovery = TaskRecovery(repo)

    with pytest.raises(InvalidTransitionError):
        scheduler.requeue_and_schedule(record.task_id, recovery)

    # 拒绝后状态未被改写，也未进入待核验 / 重排流程。
    assert repo.get(record.task_id).status == TaskStatus.QUEUED.value
    db.close()


def test_pending_normalized_to_queued_then_loaded(tmp_path: Path):
    """PENDING 重启后归位为 QUEUED，并随恢复回填进入内存队列执行。"""
    db_path = tmp_path / "ncm2.db"
    db1 = Database(db_path)
    db1.create_all()
    repo1 = TaskRepository(db1)
    record = repo1.create(task_type="batch-metadata", name="待执行样例",
                           params={"ids": [], "op": "batch_completion", "draft": {}, "scope": {}})
    task_id = record.task_id  # 保持 PENDING，未入队
    db1.close()

    db2 = Database(db_path)
    repo2 = TaskRepository(db2)
    scheduler = TaskScheduler(repo2, max_concurrent=2)
    calls: list[str] = []
    scheduler.register("batch-metadata", lambda t, e: (calls.append(t.task_id), {"summary": "x"})[1])

    TaskRecovery(repo2).reconcile_on_start()
    assert repo2.get(task_id).status == TaskStatus.QUEUED.value
    loaded = scheduler.restore_pending()
    scheduler.start()
    try:
        _wait_status(repo2, task_id, TaskStatus.SUCCEEDED)
        assert loaded == 1
        assert calls == [task_id]
    finally:
        scheduler.stop()
    db2.close()
