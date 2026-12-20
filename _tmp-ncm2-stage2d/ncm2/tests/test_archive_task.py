"""批次 C4 测试：批量归档任务接入 M6 任务中心。

- 批量 / 耗时归档统一登记 M6，逐条经 M5b 执行文件副作用；
- 进度、结果、失败原因留痕；单条失败不阻断其余条目；
- 中断任务不自动重放；重启恢复读原始 params，不重新生成预览 / 快照。

隔离临时目录 + 隔离 SQLite；不触正式库、正式资料目录与云端。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.archive_service import ArchiveService, build_archive_handler
from ncm2.library.orm import ARCHIVE_STATUS_VERIFIED
from ncm2.library.seed import seed_sample
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext
from ncm2.tasks import (
    TaskRecovery,
    TaskRepository,
    TaskScheduler,
    TaskStatus,
)

BID1 = "a10000000000000000000000000001"
BID2 = "a10000000000000000000000000002"
BID3 = "a10000000000000000000000000003"


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _make_entry(paths: Ncm2Paths, db: Database) -> ProtectedOperationEntry:
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    return ProtectedOperationEntry(guard, hs, issuer, ctx, paths.temp, database=db, isolated_test=True)


def _wait(repo: TaskRepository, task_id: str, status: TaskStatus,
          timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if repo.get(task_id).status == status.value:
            return
        time.sleep(0.01)
    raise AssertionError(f"任务 {task_id} 未进入 {status.value}")


def _put_source(paths: Ncm2Paths, bid: str, text: str) -> Path:
    p = paths.library / f"{bid}.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))
    return p


@pytest.fixture()
def env(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    seed_sample(db)
    entry = _make_entry(paths, db)
    svc = ArchiveService(db, entry, paths)
    repo = TaskRepository(db)
    scheduler = TaskScheduler(repo, entry=entry)
    scheduler.register("archive-books", build_archive_handler(svc, repo))
    yield db, svc, repo, scheduler, paths
    scheduler.stop()
    db.close()


# ---- 批量归档成功 ----

def test_batch_archive_success(env):
    db, svc, repo, scheduler, paths = env
    p1 = _put_source(paths, BID1, "第一本正文")
    p2 = _put_source(paths, BID2, "第二本正文")

    task = scheduler.submit(
        task_type="archive-books", name="批量归档",
        params={"ids": [BID1, BID2],
                "source_paths": {BID1: str(p1), BID2: str(p2)}},
    )
    scheduler.start()
    _wait(repo, task.task_id, TaskStatus.SUCCEEDED)

    result = repo.result(task.task_id)
    assert result.outcome == "success"
    assert "成功 2/2" in result.summary
    detail = json.loads(result.detail_json)
    assert len(detail["results"]) == 2
    assert all(r["ok"] for r in detail["results"])

    entries = svc.list_entries()
    assert len(entries) == 2
    assert all(e.status == ARCHIVE_STATUS_VERIFIED for e in entries)
    for e in entries:
        assert Path(e.archive_path).exists()


# ---- 部分失败不阻断其余条目 ----

def test_batch_archive_partial_failure_continues(env):
    db, svc, repo, scheduler, paths = env
    p1 = _put_source(paths, BID1, "成功条目正文")
    # BID2 不创建源文件：该条应被拒绝，且不影响 BID1。
    missing = paths.library / f"{BID2}.txt"

    task = scheduler.submit(
        task_type="archive-books", name="批量归档·部分缺失",
        params={"ids": [BID1, BID2],
                "source_paths": {BID1: str(p1), BID2: str(missing)}},
    )
    scheduler.start()
    _wait(repo, task.task_id, TaskStatus.SUCCEEDED)

    detail = json.loads(repo.result(task.task_id).detail_json)
    by_id = {r["book_id"]: r for r in detail["results"]}
    assert by_id[BID1]["ok"] is True
    assert by_id[BID2]["ok"] is False
    assert by_id[BID2]["outcome"] == "denied"

    entries = svc.list_entries()
    assert len(entries) == 1
    assert entries[0].book_id == BID1
    assert Path(entries[0].archive_path).exists()


# ---- 缺少源路径映射：逐条拒绝，不冒充成功 ----

def test_batch_archive_missing_path_mapping_rejected(env):
    db, svc, repo, scheduler, paths = env
    p1 = _put_source(paths, BID1, "有路径")
    task = scheduler.submit(
        task_type="archive-books", name="批量归档·缺路径",
        params={"ids": [BID1, BID3], "source_paths": {BID1: str(p1)}},
    )
    scheduler.start()
    _wait(repo, task.task_id, TaskStatus.SUCCEEDED)

    detail = json.loads(repo.result(task.task_id).detail_json)
    by_id = {r["book_id"]: r for r in detail["results"]}
    assert by_id[BID3]["ok"] is False
    assert "路径" in by_id[BID3]["reason"]
    assert len(svc.list_entries(BID3)) == 0


# ---- 重启恢复：读原始 params，不重新生成预览 ----

def test_archive_task_restart_reads_original_params(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db_path = paths.db_path

    p1 = _put_source(paths, BID1, "重启后归档正文")
    params = {"ids": [BID1], "source_paths": {BID1: str(p1)}}

    db1 = Database(db_path)
    db1.create_all()
    seed_sample(db1)
    repo1 = TaskRepository(db1)
    record = repo1.create(task_type="archive-books", name="重启归档", params=params)
    repo1.transition(record.task_id, TaskStatus.QUEUED)
    db1.close()

    # 模拟重启：重建连接 / 仓储 / 调度器 / 归档服务。
    db2 = Database(db_path)
    repo2 = TaskRepository(db2)
    entry = _make_entry(paths, db2)
    svc = ArchiveService(db2, entry, paths)
    scheduler = TaskScheduler(repo2, entry=entry)
    scheduler.register("archive-books", build_archive_handler(svc, repo2))

    TaskRecovery(repo2).reconcile_on_start()
    loaded = scheduler.restore_pending()
    scheduler.start()
    try:
        _wait(repo2, record.task_id, TaskStatus.SUCCEEDED)
        assert loaded == 1
        entries = svc.list_entries(BID1)
        assert len(entries) == 1
        assert entries[0].status == ARCHIVE_STATUS_VERIFIED
    finally:
        scheduler.stop()
    db2.close()


# ---- 中断任务不自动重放 ----

def test_archive_task_interrupted_not_replayed(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db_path = paths.db_path

    db1 = Database(db_path)
    db1.create_all()
    seed_sample(db1)
    repo1 = TaskRepository(db1)
    running = repo1.create(task_type="archive-books", name="执行中中断")
    repo1.transition(running.task_id, TaskStatus.QUEUED)
    repo1.transition(running.task_id, TaskStatus.RUNNING)
    db1.close()

    db2 = Database(db_path)
    repo2 = TaskRepository(db2)
    entry = _make_entry(paths, db2)
    svc = ArchiveService(db2, entry, paths)
    scheduler = TaskScheduler(repo2, entry=entry)
    calls: list[str] = []
    scheduler.register(
        "archive-books",
        lambda t, e: (calls.append(t.task_id), {"summary": "x"})[1],
    )

    TaskRecovery(repo2).reconcile_on_start()
    loaded = scheduler.restore_pending()
    scheduler.start()
    try:
        time.sleep(0.15)
        assert repo2.get(running.task_id).status == TaskStatus.INTERRUPTED.value
        assert loaded == 0
        assert calls == []
    finally:
        scheduler.stop()
    db2.close()
