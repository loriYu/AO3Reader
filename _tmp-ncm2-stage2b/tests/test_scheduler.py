"""M6-2 调度器测试：排队启动、并发上限、同类互斥、重复防护、取消、异常落记。

隔离临时目录 + 隔离 SQLite；不接触正式库、不连云端。线程门控用于稳定观察
并发 / 互斥与取消时序。
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.tasks import (
    TaskRepository,
    TaskScheduler,
    TaskStatus,
)


def _repo(tmp_path: Path) -> TaskRepository:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    return TaskRepository(db)


def _wait_status(repo: TaskRepository, task_id: str, status: TaskStatus,
                 timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        record = repo.get(task_id)
        if record.status == status.value:
            return
        time.sleep(0.01)
    raise AssertionError(f"任务 {task_id} 未在 {timeout}s 内进入 {status.value}")


def _wait_predicate(repo: TaskRepository, predicate, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("等待条件超时")


def test_submit_runs_to_success(tmp_path: Path):
    repo = _repo(tmp_path)
    done = threading.Event()
    calls = []

    def handler(task, entry):
        calls.append(task.task_id)
        return {"summary": "完成"}

    sched = TaskScheduler(repo, max_concurrent=2)
    sched.register("echo", handler)
    sched.start()
    try:
        task = sched.submit(task_type="echo", name="回显", params={"k": 1})
        _wait_status(repo, task.task_id, TaskStatus.SUCCEEDED)
        result = repo.result(task.task_id)
        assert result is not None and result.outcome == "success"
        assert result.summary == "完成"
        assert len(calls) == 1
    finally:
        sched.stop()


def test_duplicate_submit_reuses_task(tmp_path: Path):
    repo = _repo(tmp_path)
    sched = TaskScheduler(repo, max_concurrent=2)
    sched.register("echo", lambda t, e: {"summary": "x"})
    sched.start()
    try:
        first = sched.submit(task_type="echo", name="A", params={"k": 1})
        second = sched.submit(task_type="echo", name="B", params={"k": 1})
        assert first.task_id == second.task_id
        assert len(repo.list_active()) == 1
    finally:
        sched.stop()


def test_same_type_mutex(tmp_path: Path):
    repo = _repo(tmp_path)
    gate = threading.Event()
    running = []

    def handler(task, entry):
        running.append(task.task_id)
        gate.wait(timeout=3)
        return {"summary": "x"}

    sched = TaskScheduler(repo, max_concurrent=2)
    sched.register("mut", handler)
    sched.start()
    try:
        a = sched.submit(task_type="mut", name="A", params={"n": 1})
        b = sched.submit(task_type="mut", name="B", params={"n": 2})
        # 等第一个进入执行。
        _wait_predicate(repo, lambda: a.task_id in running)
        # 同类互斥：第二个仍排队，未进入执行。
        assert b.task_id not in running
        b_record = repo.get(b.task_id)
        assert b_record.status == TaskStatus.QUEUED.value
        gate.set()
        _wait_status(repo, b.task_id, TaskStatus.SUCCEEDED)
    finally:
        sched.stop()


def test_concurrent_limit_one(tmp_path: Path):
    repo = _repo(tmp_path)
    gate = threading.Event()
    concurrent = 0
    peak = 0
    lock = threading.Lock()

    def handler(task, entry):
        nonlocal concurrent, peak
        with lock:
            concurrent += 1
            peak = max(peak, concurrent)
        gate.wait(timeout=3)
        with lock:
            concurrent -= 1
        return {"summary": "x"}

    sched = TaskScheduler(repo, max_concurrent=1)
    sched.register("lim", handler)
    sched.start()
    try:
        a = sched.submit(task_type="lim", name="A", params={"n": 1})
        b = sched.submit(task_type="lim", name="B", params={"n": 2})
        _wait_predicate(repo, lambda: a.task_id in [r.task_id for r in repo.list_active()])
        time.sleep(0.05)
        gate.set()
        _wait_status(repo, b.task_id, TaskStatus.SUCCEEDED)
        assert peak <= 1
    finally:
        sched.stop()


def test_cancel_before_start_finishes_cancelled(tmp_path: Path):
    repo = _repo(tmp_path)
    started = threading.Event()

    def handler(task, entry):
        started.set()
        return {"summary": "x"}

    sched = TaskScheduler(repo, max_concurrent=1)
    sched.register("cc", handler)
    sched.start()
    try:
        task = sched.submit(task_type="cc", name="待取消")
        sched.request_cancel(task.task_id)
        _wait_status(repo, task.task_id, TaskStatus.CANCELLED)
        assert not started.is_set()  # 未执行 handler
        result = repo.result(task.task_id)
        assert result is not None and result.outcome == "cancelled"
    finally:
        sched.stop()


def test_handler_failure_marks_failed(tmp_path: Path):
    repo = _repo(tmp_path)

    def handler(task, entry):
        raise RuntimeError("IO 失败")

    sched = TaskScheduler(repo, max_concurrent=2)
    sched.register("fl", handler)
    sched.start()
    try:
        task = sched.submit(task_type="fl", name="失败")
        _wait_status(repo, task.task_id, TaskStatus.FAILED)
        result = repo.result(task.task_id)
        assert result is not None and result.outcome == "failed"
        assert "IO 失败" in result.summary
    finally:
        sched.stop()


def test_unregistered_handler_failed(tmp_path: Path):
    repo = _repo(tmp_path)
    sched = TaskScheduler(repo, max_concurrent=2)
    sched.start()
    try:
        task = sched.submit(task_type="ghost", name="未登记")
        _wait_status(repo, task.task_id, TaskStatus.FAILED)
        failed = repo.get(task.task_id)
        assert "未登记" in failed.error_message
        assert failed.error_code == "KeyError"
    finally:
        sched.stop()


def test_cancel_during_run_finishes_cancelled(tmp_path: Path):
    repo = _repo(tmp_path)
    entered = threading.Event()
    finish = threading.Event()

    def handler(task, entry):
        entered.set()
        finish.wait(timeout=3)
        return {"summary": "x"}

    sched = TaskScheduler(repo, max_concurrent=1)
    sched.register("cr", handler)
    sched.start()
    try:
        task = sched.submit(task_type="cr", name="执行中取消")
        entered.wait(timeout=3)
        sched.request_cancel(task.task_id)
        finish.set()
        _wait_status(repo, task.task_id, TaskStatus.CANCELLED)
    finally:
        sched.stop()


def test_failed_task_does_not_block_later_tasks(tmp_path: Path):
    repo = _repo(tmp_path)
    order = []

    def bad(task, entry):
        raise RuntimeError("坏")

    def good(task, entry):
        order.append(task.task_id)
        return {"summary": "好"}

    sched = TaskScheduler(repo, max_concurrent=1)
    sched.register("bad", bad)
    sched.register("good", good)
    sched.start()
    try:
        bad_task = sched.submit(task_type="bad", name="坏", params={"n": 1})
        good_task = sched.submit(task_type="good", name="好", params={"n": 1})
        _wait_status(repo, bad_task.task_id, TaskStatus.FAILED)
        _wait_status(repo, good_task.task_id, TaskStatus.SUCCEEDED)
        assert order == [good_task.task_id]
    finally:
        sched.stop()
