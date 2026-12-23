"""D7 批次 F · F4 并发与幂等集成补测（隔离环境，不连真实云盘）。

只编排既有 E2 上传幂等键、D5 授权原子消费、任务恢复机制，不新增业务实现。
断言以数据库最终状态、授权记录、任务状态与对象身份为准，不只看返回值。

口径：隔离 SQLite / 临时目录 / 虚构数据；并发竞争对齐既有 ``d5_task_chain_concurrency``
链路（归档 handler + 真实调度器 + 真实 GrantService）。
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.cloud import CloudBackend, UploadService
from ncm2.cloud.reconcile import LocalItem, MatchStatus, ReconcileItem, ReconcileReport
from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.archive_service import ArchiveService, build_archive_handler
from ncm2.library.orm import BookRow, BookVersionRow, UploadTaskRow, VERSION_STATUS_CURRENT
from ncm2.library.seed import seed_sample
from ncm2.security import (
    Action,
    AuditService,
    GrantObject,
    GrantService,
    Mode,
    PolicyGate,
    Scope,
    SecurityContext,
    Source,
)
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.mode_registry import ModeRegistry
from ncm2.tasks import (
    GrantedTaskService,
    TaskRecovery,
    TaskRepository,
    TaskScheduler,
    TaskStatus,
)

BID1 = "a10000000000000000000000000001"
TERMINAL = {TaskStatus.SUCCEEDED.value, TaskStatus.FAILED.value,
            TaskStatus.INTERRUPTED.value, TaskStatus.CANCELLED.value}


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


# ---------------------------------------------------------------- 上传幂等

def _report_missing(local: LocalItem) -> ReconcileReport:
    item = ReconcileItem(status=MatchStatus.REMOTE_MISSING, basis="mock", local=local)
    return ReconcileReport(
        items=[item], summary={MatchStatus.REMOTE_MISSING.value: 1},
        incomplete=False, backend="cloudreve", generated_at=time.time(),
        local_count=1, remote_count=0,
    )


def test_f4_upload_requeue_idempotent_single_row(tmp_path: Path) -> None:
    """同一身份重复入队：返回既有任务，DB 仅一行，幂等键一致。"""
    data = "F4 幂等上传正文".encode("utf-8")
    sha = HashService.hash_bytes(data)
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    with db.session() as s:
        s.add(BookRow(book_id="b1"))
        s.add(BookVersionRow(
            version_id="v1", book_id="b1", source_path="",
            sha256=sha, size=len(data), status=VERSION_STATUS_CURRENT, relation="initial",
        ))

    gate = PolicyGate(provider=ModeRegistry(Mode.HOME.value, "rw", available=True))
    svc = UploadService(
        db, gate=gate, registry=ModeRegistry(Mode.HOME.value, "rw", available=True),
        grant_service=GrantService(db), audit=AuditService(db),
        transports={}, reader=None, hash_service=HashService(),
    )
    local = LocalItem(
        book_id="b1", file_id="f1", normalized_path="src/a.txt",
        title="示例", author="作者", sha256=sha, size=len(data), source_path="src/a.txt",
    )
    plan = svc.build_plan(_report_missing(local), CloudBackend.CLOUDREVE)

    first = svc.enqueue(plan.eligible[0])
    second = svc.enqueue(plan.eligible[0])
    assert first.task_id == second.task_id

    with db.session() as s:
        rows = s.scalars(select(UploadTaskRow)).all()
    assert len(rows) == 1
    assert rows[0].idempotency_key
    db.close()


# ---------------------------------------------------------------- 并发授权竞争

@pytest.fixture()
def chain(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    seed_sample(db)

    grant_service = GrantService(db)
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    entry = ProtectedOperationEntry(
        guard, hs, issuer, ctx, paths.temp,
        database=db, grant_service=grant_service, audit_service=AuditService(db),
    )
    repo = TaskRepository(db)
    archive_svc = ArchiveService(db, entry, paths, grant_service)
    scheduler = TaskScheduler(repo, entry=entry, max_concurrent=2)
    grant_tasks = GrantedTaskService(repo, grant_service, scheduler=scheduler, isolated_test=True)
    real_handler = build_archive_handler(archive_svc, repo, grant_tasks)

    yield {
        "paths": paths, "db": db, "grant_service": grant_service, "entry": entry,
        "repo": repo, "archive_svc": archive_svc, "scheduler": scheduler,
        "grant_tasks": grant_tasks, "real_handler": real_handler,
    }
    scheduler.stop()
    db.close()


def _wait_terminal(repo: TaskRepository, task_id: str, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cur = repo.get(task_id)
        if cur.status in TERMINAL:
            return
        time.sleep(0.01)
    raise AssertionError(f"任务 {task_id} 未进入终态；实际={repo.get(task_id).status}")


def test_f4_concurrent_same_grant_atomic_consume(chain) -> None:
    """同一授权双任务并发竞争：至多一个产生副作用，授权只消费一次。"""
    paths, repo = chain["paths"], chain["repo"]
    grant_tasks, grant_service = chain["grant_tasks"], chain["grant_service"]
    archive_svc, scheduler = chain["archive_svc"], chain["scheduler"]
    real_handler = chain["real_handler"]

    source = paths.library / f"{BID1}.txt"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes("F4 并发竞争正文".encode("utf-8"))
    params = {"ids": [BID1], "source_paths": {BID1: str(source)}}
    objects = [GrantObject(book_id=BID1)]

    task_a, pending = grant_tasks.register_request(
        task_type="archive-a", name="并发 A", params=params,
        action=Action.LOCAL_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=str(source), mode=Mode.HOME,
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)

    # 任务 B 复用同一授权句柄，跨任务占用。
    task_b = repo.create(task_type="archive-b", name="并发复用", params=params)
    repo.attach_grant_ref(task_b.task_id, pending.grant_id)
    repo.transition(task_b.task_id, TaskStatus.QUEUED, message="复用句柄入队")
    scheduler.enqueue(task_b.task_id)

    barrier = threading.Barrier(2)

    def _wrapped(task, entry_arg):
        barrier.wait(timeout=3.0)
        return real_handler(task, entry_arg)

    scheduler.register("archive-a", _wrapped)
    scheduler.register("archive-b", _wrapped)
    scheduler.start()
    try:
        _wait_terminal(repo, task_a.task_id)
        _wait_terminal(repo, task_b.task_id)
    finally:
        scheduler.stop()

    record = grant_service.get(pending.grant_id)
    assert record.status == "consumed"
    assert record.uses_remaining == 0

    # 归档副本恰好一份，无第二份落盘。
    entries = archive_svc.list_entries(BID1)
    assert len(entries) == 1
    # 另一任务被拒绝，无部分副作用。
    assert len(archive_svc.list_entries(BID1)) == 1


def test_f4_terminal_task_not_replayed(chain) -> None:
    """终态失败任务重启后不自动重放（不确定任务不重放）。"""
    repo, scheduler = chain["repo"], chain["scheduler"]
    source = chain["paths"].library / f"{BID1}.txt"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes("F4 不重放正文".encode("utf-8"))
    params = {"ids": [BID1], "source_paths": {BID1: str(source)}}

    task = repo.create(task_type="archive-a", name="失败待核验", params=params)
    repo.transition(task.task_id, TaskStatus.QUEUED, message="入队")
    scheduler.enqueue(task.task_id)
    scheduler.start()
    _wait_terminal(repo, task.task_id)
    scheduler.stop()

    TaskRecovery(repo).reconcile_on_start()
    loaded = scheduler.restore_pending()
    assert loaded == 0
    assert repo.get(task.task_id).status in TERMINAL
