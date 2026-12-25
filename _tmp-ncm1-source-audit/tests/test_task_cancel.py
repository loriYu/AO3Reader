"""任务中心取消：挂起任务能直接取消、运行中只发请求、已结束给结果码、清理只删已结束。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import TaskStatus  # noqa: E402
from novelcloud.core.tasks import TaskCenter  # noqa: E402
from novelcloud.db.models import Book, TaskRecord  # noqa: E402
from novelcloud.db.session import Database  # noqa: E402


@pytest.fixture()
def center(tmp_path):
    cfg = Config({"data_root": str(tmp_path / "data"), "min_free_gb": 0.2}, path=tmp_path / "config.json")
    cfg.save()
    cfg.ensure_dirs()
    db = Database(cfg.db_path)
    db.create_all()
    tc = TaskCenter(db, cfg, {})
    yield tc, db
    db.close()


def _add(db, status, type_="import", confirm_prompted=1, serial_prompted=1):
    with db.session() as s:
        record = TaskRecord(
            type=type_,
            status=status,
            priority=100,
            payload="{}",
            message="旧消息",
            confirm_prompted=confirm_prompted,
            serial_prompted=serial_prompted,
        )
        s.add(record)
        s.flush()
        task_id = record.task_id
    return task_id


def _get(db, task_id):
    with db.session() as s:
        record = s.get(TaskRecord, task_id)
        return (record.status, record.message, bool(record.cancel_requested)) if record else None


@pytest.mark.parametrize("status", [TaskStatus.PENDING, TaskStatus.WAITING_PASSWORD, TaskStatus.WAITING_CONFIRM])
def test_cancel_hanging_task_takes_effect(center, status):
    """等密码 / 等确认 / 排队中：点取消必须立刻变已取消，而不是毫无反应。"""
    tc, db = center
    task_id = _add(db, status)
    assert tc.cancel(task_id) == "cancelled"
    state, message, _ = _get(db, task_id)
    assert state == TaskStatus.CANCELLED
    assert "已取消" in message


def test_cancel_running_only_requests(center):
    """运行中的任务不能硬杀，只打标记并把说明改成「取消中」，界面才看得出有反应。"""
    tc, db = center
    task_id = _add(db, TaskStatus.RUNNING)
    assert tc.cancel(task_id) == "stopping"
    state, message, requested = _get(db, task_id)
    assert state == TaskStatus.RUNNING
    assert requested is True
    assert "取消中" in message
    assert tc._cancel_flags.get(task_id) is True


def test_cancel_finished_is_noop(center):
    """已成功 / 已失败：返回 finished，状态不动，不伪造取消。"""
    tc, db = center
    for status in (TaskStatus.SUCCESS, TaskStatus.FAILED, TaskStatus.CANCELLED):
        task_id = _add(db, status)
        assert tc.cancel(task_id) == "finished"
        assert _get(db, task_id)[0] == status


def test_cancel_unknown_task(center):
    tc, db = center
    assert tc.cancel("不存在") == "notfound"


def test_purge_finished_only_removes_ended(center):
    tc, db = center
    done = _add(db, TaskStatus.SUCCESS)
    failed = _add(db, TaskStatus.FAILED)
    waiting = _add(db, TaskStatus.WAITING_PASSWORD)
    removed, kept = tc.purge_finished([done, failed, waiting])
    assert removed == 2
    assert kept == 0
    assert _get(db, done) is None
    assert _get(db, failed) is None
    assert _get(db, waiting)[0] == TaskStatus.WAITING_PASSWORD


def test_purge_keeps_import_whose_dialog_never_shown(center):
    """导入成功但两个结果窗都没弹过：删了那批书的去处就再也查不到，必须留着。"""
    tc, db = center
    task_id = _add(db, TaskStatus.SUCCESS, confirm_prompted=0, serial_prompted=0)
    removed, kept = tc.purge_finished([task_id])
    assert (removed, kept) == (0, 1)
    assert _get(db, task_id) is not None


def test_retry_after_cancel(center):
    """取消后能重试：状态回待处理，取消标记清掉。"""
    tc, db = center
    task_id = _add(db, TaskStatus.WAITING_PASSWORD)
    tc.cancel(task_id)
    assert tc.retry(task_id, force=True) is True
    assert _get(db, task_id)[0] == TaskStatus.PENDING
    assert tc._cancel_flags.get(task_id) is None


def test_list_tasks_puts_running_on_top_and_counts(center):
    """一堆同时间入队的任务里，运行中的必须排最前，否则用户会以为全在排队。"""
    tc, db = center
    for _ in range(3):
        _add(db, TaskStatus.PENDING, type_="version_update")
    _add(db, TaskStatus.SUCCESS, type_="version_update")
    running_id = _add(db, TaskStatus.RUNNING, type_="version_update")

    rows = tc.list_tasks(with_payload=False, limit=10)
    assert rows[0]["task_id"] == running_id
    assert tc.status_counts()[TaskStatus.RUNNING] == 1
    assert tc.status_counts()[TaskStatus.PENDING] == 3


def test_active_target_ids_only_returns_unfinished_books(center):
    tc, db = center
    with db.session() as s:
        s.add(TaskRecord(type="version_update", status=TaskStatus.PENDING, priority=100,
                         payload=json.dumps({"book_id": "book-active"})))
        s.add(TaskRecord(type="version_update", status=TaskStatus.SUCCESS, priority=100,
                         payload=json.dumps({"book_id": "book-done"})))
        s.add(TaskRecord(type="upload", status=TaskStatus.PENDING, priority=100,
                         payload=json.dumps({"book_id": "book-upload"})))
    assert tc.active_target_ids("version_update") == {"book-active"}


def test_list_tasks_resolves_book_title_for_display(center):
    tc, db = center
    with db.session() as s:
        book = Book(title="排队之书", author="某作者", completion="未知", confirmed=True)
        s.add(book)
        s.flush()
        s.add(TaskRecord(type="version_update", status=TaskStatus.PENDING, priority=300,
                         payload=json.dumps({"book_id": book.book_id})))
    rows = tc.list_tasks(with_payload=False, with_targets=True, limit=10)
    target = next(r for r in rows if r["type"] == "version_update")
    assert target["target_title"] == "排队之书"
    assert target["target_id"]


def test_workers_follow_task_concurrency_not_a_hardcoded_two(center):
    """上传是一文件一任务，工作线程数要按「同时处理任务数」来，不能固定在 2。"""
    tc, db = center
    tc.config.set("task_concurrency", 7)
    tc.start()
    try:
        alive = [t for t in tc._threads if t.is_alive()]
        assert len(alive) == 7, f"应该起 7 个 worker，实际 {len(alive)}"
        # 调大即时加线程，不要求重启
        assert tc.ensure_workers(9) == 9
        # 调小不硬杀（正在跑的任务不能被砍），等重启
        assert tc.ensure_workers(3) == 9
    finally:
        tc.stop(timeout=2)
