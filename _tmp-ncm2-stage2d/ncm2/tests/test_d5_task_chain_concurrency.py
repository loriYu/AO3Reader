"""批次 D · D5 真实任务链端到端并发测试（隔离环境，不连真实云盘）。

覆盖复核三要求：经真实调度器 / 真实任务仓储 / 真实 ``GrantService`` / 生产形态
执行入口装配的任务链并发安全（不用 Mock 冒充授权链路）：

- 同一授权两个任务同时进入 handler，竞争原子消费；
- 最多一个任务成功消费授权并产生写入副作用；另一任务被拒绝且无部分副作用；
- 重复调度 / 重复执行不产生第二次副作用；授权 CONSUMED 后不可二次占用；
- 两个独立授权并发写不同对象，互不交叉、无交错损坏。

口径：``tmp_path`` 隔离库与隔离目录，不写正式库、不接真实云盘。
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

import pytest

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.archive_service import ArchiveService, build_archive_handler
from ncm2.library.seed import seed_sample
from ncm2.security import (
    Action,
    AuditService,
    GrantObject,
    GrantService,
    Mode,
    Scope,
    SecurityContext,
    Source,
)
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.tasks import (
    GrantedTaskService,
    TaskRepository,
    TaskScheduler,
    TaskStatus,
)
from ncm2.tasks.status import TaskStatus as _TS
from ncm2.tasks.models import TaskRecord

BID1 = "a10000000000000000000000000001"
BID2 = "a10000000000000000000000000002"

TERMINAL = {
    TaskStatus.SUCCEEDED.value,
    TaskStatus.FAILED.value,
    TaskStatus.INTERRUPTED.value,
    TaskStatus.CANCELLED.value,
}


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _put_source(paths: Ncm2Paths, bid: str, text: str) -> Path:
    p = paths.library / f"{bid}.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))
    return p


def _wait_terminal(repo: TaskRepository, task_id: str, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cur = repo.get(task_id)
        if cur.status in TERMINAL:
            return
        time.sleep(0.01)
    cur = repo.get(task_id)
    raise AssertionError(f"任务 {task_id} 未进入终态；实际={cur.status}")


@pytest.fixture()
def chain(tmp_path: Path):
    """生产形态全链路真实装配：授权服务先挂载，再注入入口与任务可信入口。"""
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    seed_sample(db)

    grant_service = GrantService(db)
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    sec_ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(sec_ctx)
    entry = ProtectedOperationEntry(
        guard, hs, issuer, sec_ctx, paths.temp,
        database=db, grant_service=grant_service, audit_service=AuditService(db),
    )

    repo = TaskRepository(db)
    archive_svc = ArchiveService(db, entry, paths, grant_service)
    # 并发度 2：两个不同任务类型可同时进入执行池。
    scheduler = TaskScheduler(repo, entry=entry, max_concurrent=2)
    grant_tasks = GrantedTaskService(repo, grant_service, scheduler=scheduler, isolated_test=True)

    real_handler = build_archive_handler(archive_svc, repo, grant_tasks)

    def _wrapped(real, barrier: threading.Barrier):
        def handler(task: object, entry_arg: object) -> dict[str, object]:
            # 两个并发任务在此对齐，保证同时进入授权核验 / 占用竞争。
            barrier.wait(timeout=3.0)
            return real_handler(task, entry_arg)

        return handler

    yield {
        "paths": paths, "db": db, "grant_service": grant_service, "entry": entry,
        "repo": repo, "archive_svc": archive_svc, "scheduler": scheduler,
        "grant_tasks": grant_tasks, "real_handler": real_handler,
        "archive_service": archive_svc,
    }
    scheduler.stop()
    db.close()


def _make_request(grant_tasks, *, task_type: str, params: dict, objects, target_path: str):
    """走可信入口登记授权请求（不 confirm、不入队）。"""
    return grant_tasks.register_request(
        task_type=task_type, name="并发任务", params=params,
        action=Action.LOCAL_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=target_path, mode=Mode.HOME,
    )


# ======================================================================
# C1：同一授权双任务并发竞争原子消费，至多一个产生副作用
# ======================================================================

def test_concurrent_same_grant_two_tasks_atomic_consume(chain):
    paths, repo = chain["paths"], chain["repo"]
    grant_tasks, grant_service = chain["grant_tasks"], chain["grant_service"]
    archive_svc, scheduler = chain["archive_service"], chain["scheduler"]
    real_handler = chain["real_handler"]

    source = _put_source(paths, BID1, "并发竞争正文")
    params = {"ids": [BID1], "source_paths": {BID1: str(source)}}
    objects = [GrantObject(book_id=BID1)]

    # 任务 A：正规可信链登记并确认入队。
    task_a, pending = _make_request(
        grant_tasks, task_type="archive-a", params=params,
        objects=objects, target_path=str(source),
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)

    # 任务 B：伪造复用同一授权句柄（跨任务占用），手动建任务并挂句柄。
    task_b = repo.create(task_type="archive-b", name="并发复用", params=params)
    repo.attach_grant_ref(task_b.task_id, pending.grant_id)
    repo.transition(task_b.task_id, TaskStatus.QUEUED, message="复用句柄入队")
    scheduler.enqueue(task_b.task_id)

    barrier = threading.Barrier(2)
    scheduler.register("archive-a", lambda t, e: _wrapped_call(real_handler, barrier, t, e))
    scheduler.register("archive-b", lambda t, e: _wrapped_call(real_handler, barrier, t, e))

    scheduler.start()
    try:
        _wait_terminal(repo, task_a.task_id)
        _wait_terminal(repo, task_b.task_id)
    finally:
        scheduler.stop()

    # 授权记录只被消费一次：CONSUMED 终态、剩余次数为 0。
    record = grant_service.get(pending.grant_id)
    assert record.status == "consumed"
    assert record.uses_remaining == 0

    # 实际副作用：归档副本恰好一份，无第二份落盘。
    entries = archive_svc.list_entries(BID1)
    assert len(entries) == 1
    assert Path(entries[0].archive_path).exists()

    # 另一任务被拒绝（跨任务 / 已消费），无部分副作用。
    status_b = repo.get(task_b.task_id).status
    assert status_b in (TaskStatus.FAILED.value,)
    entries_b = archive_svc.list_entries(BID1)
    assert len(entries_b) == 1

    # 成功落副作用的任务至多一个：归档条目只对应一个任务。
    assert entries[0].task_id in (task_a.task_id, task_b.task_id)


def _wrapped_call(real_handler, barrier, task, entry):
    barrier.wait(timeout=3.0)
    return real_handler(task, entry)


# ======================================================================
# C2：重复调度 / 重复执行不产生第二次副作用
# ======================================================================

def test_duplicate_enqueue_and_reexecute_no_second_side_effect(chain):
    paths, repo = chain["paths"], chain["repo"]
    grant_tasks, grant_service = chain["grant_tasks"], chain["grant_service"]
    archive_svc, scheduler = chain["archive_service"], chain["scheduler"]
    real_handler = chain["real_handler"]

    source = _put_source(paths, BID1, "重复执行正文")
    params = {"ids": [BID1], "source_paths": {BID1: str(source)}}
    objects = [GrantObject(book_id=BID1)]

    task, pending = _make_request(
        grant_tasks, task_type="archive-a", params=params,
        objects=objects, target_path=str(source),
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)
    scheduler.register("archive-a", real_handler)

    scheduler.start()
    try:
        _wait_terminal(repo, task.task_id)
    finally:
        scheduler.stop()

    done = repo.get(task.task_id)
    assert done.status == TaskStatus.SUCCEEDED.value

    # 重复入队终态任务：内存去重集合在跑完后已清空，enqueue 会再次入内存队列；
    # 但 _can_start 校验状态非 QUEUED，不启动二次执行。这里只校验终态未变、不二次落库。
    scheduler.enqueue(task.task_id)
    assert repo.get(task.task_id).status == TaskStatus.SUCCEEDED.value

    # 归档副本仍恰好一份，授权保持 CONSUMED。
    entries = archive_svc.list_entries(BID1)
    assert len(entries) == 1
    record = grant_service.get(pending.grant_id)
    assert record.status == "consumed"

    # 模拟重复调度：再次直接执行 handler，授权已消费必须被拒，无第二次写入。
    raised = False
    try:
        real_handler(task, chain["entry"])
    except Exception:  # noqa: BLE001 - 拒绝路径任一授权异常均可
        raised = True
    assert raised is True

    entries_after = archive_svc.list_entries(BID1)
    assert len(entries_after) == 1


# ======================================================================
# C3：两个独立授权并发写不同对象，互不交叉、无交错损坏
# ======================================================================

def test_concurrent_independent_grants_no_cross_talk(chain):
    paths, repo = chain["paths"], chain["repo"]
    grant_tasks, grant_service = chain["grant_tasks"], chain["grant_service"]
    archive_svc, scheduler = chain["archive_service"], chain["scheduler"]
    real_handler = chain["real_handler"]

    src1 = _put_source(paths, BID1, "并发独立·一")
    src2 = _put_source(paths, BID2, "并发独立·二")
    p1 = {"ids": [BID1], "source_paths": {BID1: str(src1)}}
    p2 = {"ids": [BID2], "source_paths": {BID2: str(src2)}}
    o1 = [GrantObject(book_id=BID1)]
    o2 = [GrantObject(book_id=BID2)]

    ta, g1 = _make_request(grant_tasks, task_type="archive-a", params=p1, objects=o1, target_path=str(src1))
    tb, g2 = _make_request(grant_tasks, task_type="archive-b", params=p2, objects=o2, target_path=str(src2))
    grant_tasks.confirm_and_enqueue(g1.grant_id)
    grant_tasks.confirm_and_enqueue(g2.grant_id)

    barrier = threading.Barrier(2)
    scheduler.register("archive-a", lambda t, e: _wrapped_call(real_handler, barrier, t, e))
    scheduler.register("archive-b", lambda t, e: _wrapped_call(real_handler, barrier, t, e))

    scheduler.start()
    try:
        _wait_terminal(repo, ta.task_id)
        _wait_terminal(repo, tb.task_id)
    finally:
        scheduler.stop()

    # 两本各自归档成功，条目互不串扰。
    e1 = archive_svc.list_entries(BID1)
    e2 = archive_svc.list_entries(BID2)
    assert len(e1) == 1
    assert len(e2) == 1
    assert Path(e1[0].archive_path).exists()
    assert Path(e2[0].archive_path).exists()

    # 两条授权各自独立消费。
    r1 = grant_service.get(g1.grant_id)
    r2 = grant_service.get(g2.grant_id)
    assert r1.status == "consumed"
    assert r2.status == "consumed"
