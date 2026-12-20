"""M6-5 任务中心与 M5b 安全入口集成测试。

验证：
- 任务 handler 只能经统一入口执行受保护操作，正常链路成功；
- 无许可 / 许可已消费时受保护副作用被拒绝，文件不变；
- 已消费许可不可复用；
- 任务中心（tasks 包）不直连适配器、不构造装配凭证。

隔离临时目录 + 隔离 SQLite；不触正式库与云端。
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.security import OperationKind
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext
from ncm2.tasks import TaskRepository, TaskScheduler, TaskStatus

SRC_TASKS = Path(__file__).resolve().parent.parent / "src" / "ncm2" / "tasks"


def _make_entry(root: Path) -> ProtectedOperationEntry:
    guard = PathGuard([root])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    return ProtectedOperationEntry(guard, hs, issuer, ctx, root / "stage", isolated_test=True)


def _wait(repo: TaskRepository, task_id: str, status: TaskStatus, timeout: float = 3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if repo.get(task_id).status == status.value:
            return
        time.sleep(0.01)
    raise AssertionError(f"未进入 {status.value}")


def _repo(tmp_path: Path) -> TaskRepository:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    return TaskRepository(db)


def test_delete_via_entry_success(tmp_path: Path):
    entry = _make_entry(tmp_path)
    repo = _repo(tmp_path)
    target = tmp_path / "del.bin"
    target.write_bytes(b"x")

    def handler(task, entry):
        permit = entry.issue_permit(
            operation=OperationKind.DESTRUCTIVE, subject="book-1", target=str(target),
            scope="library",
        )
        res = entry.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
        return {"summary": f"删除 {res.payload}"}

    sched = TaskScheduler(repo, entry=entry)
    sched.register("delete", handler)
    sched.start()
    try:
        task = sched.submit(task_type="delete", name="入口删除")
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
        assert not target.exists()
        assert repo.result(task.task_id).outcome == "success"
    finally:
        sched.stop()


def test_no_permit_delete_rejected_file_unchanged(tmp_path: Path):
    entry = _make_entry(tmp_path)
    repo = _repo(tmp_path)
    target = tmp_path / "keep.bin"
    target.write_bytes(b"keep")

    def handler(task, entry):
        res = entry.execute(None, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
        if not res.ok:
            raise PermissionError(f"无许可被拒绝: {res.reason}")
        return {}

    sched = TaskScheduler(repo, entry=entry)
    sched.register("delete", handler)
    sched.start()
    try:
        task = sched.submit(task_type="delete", name="无许可删除")
        _wait(repo, task.task_id, TaskStatus.FAILED)
        # 副作用未发生：文件仍在、内容不变。
        assert target.exists()
        assert target.read_bytes() == b"keep"
        failed = repo.get(task.task_id)
        assert failed.error_code == "PermissionError"
    finally:
        sched.stop()


def test_consumed_permit_not_reused(tmp_path: Path):
    entry = _make_entry(tmp_path)
    repo = _repo(tmp_path)
    target = tmp_path / "reuse.bin"
    target.write_bytes(b"x")
    second_outcome: dict[str, object] = {}

    def handler(task, entry):
        permit = entry.issue_permit(
            operation=OperationKind.DESTRUCTIVE, subject="book-1", target=str(target),
            scope="library",
        )
        first = entry.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
        # 同一许可第二次执行：已消费，必须被拒绝。
        second = entry.execute(permit, OperationKind.DESTRUCTIVE, target, {"action": "delete"})
        second_outcome["outcome"] = second.outcome
        return {"summary": f"first={first.outcome}, second={second.outcome}"}

    sched = TaskScheduler(repo, entry=entry)
    sched.register("delete", handler)
    sched.start()
    try:
        task = sched.submit(task_type="delete", name="许可复用")
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
        assert target.exists() is False
        assert second_outcome["outcome"].value == "denied"
    finally:
        sched.stop()


def test_archive_replace_via_entry_success(tmp_path: Path):
    entry = _make_entry(tmp_path)
    repo = _repo(tmp_path)
    target = tmp_path / "pkg.zip"
    target.write_bytes(b"old")
    staged = tmp_path / "stage" / "s.bin"
    staged.parent.mkdir(parents=True, exist_ok=True)
    staged.write_bytes(b"new")

    def handler(task, entry):
        permit = entry.issue_permit(
            operation=OperationKind.DESTRUCTIVE, subject="book-1", target=str(target),
            scope="library",
        )
        res = entry.execute(permit, OperationKind.DESTRUCTIVE, target,
                            {"action": "archive_replace", "staged": str(staged)})
        return {"summary": res.payload}

    sched = TaskScheduler(repo, entry=entry)
    sched.register("archive", handler)
    sched.start()
    try:
        task = sched.submit(task_type="archive", name="归档替换")
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
        assert target.read_bytes() == b"new"
    finally:
        sched.stop()


def test_task_center_does_not_depend_on_adapters():
    """静态约束：tasks 包不导入底层适配器或装配凭证，业务层无法经任务中心直连副作用。"""
    blocked = {"LocalFileGateway", "ArchiveStorage", "AssemblyCredential", "ExecutionTicket"}
    for py in SRC_TASKS.rglob("*.py"):
        text = py.read_text(encoding="utf-8")
        for token in blocked:
            assert token not in text, f"{py.name} 引用了受保护装配类型 {token}"
