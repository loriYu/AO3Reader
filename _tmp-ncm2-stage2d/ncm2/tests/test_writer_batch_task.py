"""批次 B3 测试：有限范围批量整理经 M6 任务中心逐条执行。

- 只处理用户明确选中的 book_id，不默认全库；
- 逐条经 M5b 入口签发许可；单条失败不影响其余条目；
- 进度 / 结果落 M6 仓储，成功 / 失败 / 跳过可区分。
隔离临时目录 + 隔离 SQLite，不触正式库与云端。
"""

from __future__ import annotations

import time
from pathlib import Path

from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library import LibraryReader, LibraryWriter, seed_sample
from ncm2.library.models import CHANGE_OK
from ncm2.library.orm import BookRow, MetadataOpRecord
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext
from ncm2.tasks import TaskRepository, TaskScheduler, TaskStatus

BID1 = "a10000000000000000000000000001"
BID2 = "a10000000000000000000000000002"
BID3 = "a10000000000000000000000000003"
MISSING = "no-such-id"


def _entry(root: Path, db: Database):
    guard = PathGuard([root])
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    from ncm2.security.entry_point import ProtectedOperationEntry
    return ProtectedOperationEntry(
        guard, HashService(), issuer, ctx, root / "stage", database=db,
        isolated_test=True,
    )


def _wait(repo: TaskRepository, task_id: str, status: TaskStatus, timeout: float = 3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if repo.get(task_id).status == status.value:
            return
        time.sleep(0.01)
    raise AssertionError(f"未进入 {status.value}")


def _completion(db: Database, book_id: str) -> str:
    with db.session() as s:
        return s.get(BookRow, book_id).completion


def test_batch_task_runs_selected_books_with_partial_failure(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    seed_sample(db)
    entry = _entry(tmp_path, db)
    writer = LibraryWriter(db, entry)
    reader = LibraryReader(db)
    repo = TaskRepository(db)

    # 用户明确选中 4 本（含一个不存在 ID，用于验证失败对象被标记、不牵连其余）。
    ids = [BID1, BID2, BID3, MISSING]
    draft = {"completion": "已完结"}

    # 先确认预览：仅有效（CHANGE_OK）条目进入写回范围白名单及其并发快照。
    preview = writer.preview_batch(ids, "batch_completion", draft)
    scope = {
        e.book_id: e.expected_updated_at
        for e in preview.entries
        if e.status == CHANGE_OK
    }

    def handler(task, entry):
        repo.update_progress(task.task_id, stage="批量整理", done=0, total=len(ids))

        def on_progress(done: int, total: int) -> None:
            repo.update_progress(task.task_id, done=done, total=total)

        results = writer.apply_batch(
            ids, draft, "batch_completion", task_id=task.task_id, on_progress=on_progress,
            scope=scope,
        )
        ok = sum(1 for r in results if r["ok"])
        changed = sum(1 for r in results if r["changed"])
        return {
            "summary": f"成功 {ok}/{len(results)}，实际变更 {changed}",
            "results": results,
        }

    sched = TaskScheduler(repo, entry=entry)
    sched.register("batch-completion", handler)
    sched.start()
    try:
        task = sched.submit(task_type="batch-completion", name="批量改完结", params={"ids": ids})
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)

        # 进度与结果落仓储。
        snap = repo.progress_snapshot(task.task_id)
        assert snap["progress_done"] == len(ids)
        assert snap["progress_total"] == len(ids)
        result = repo.result(task.task_id)
        results = result.detail_json and __import__("json").loads(result.detail_json)["results"]

        by_id = {r["book_id"]: r for r in results}
        # 不存在对象被标记失败，且没有写库记录。
        assert by_id[MISSING]["ok"] is False
        assert by_id[MISSING]["outcome"] == "denied"
        # BID2 实际变更；BID1/BID3 本就已完结，判为未变更。
        assert by_id[BID2]["changed"] is True
        assert by_id[BID1]["changed"] is False
        assert by_id[BID3]["changed"] is False

        # 库内结果：BID2 改为已完结；其余未被错误改写。
        assert _completion(db, BID2) == "已完结"
        assert _completion(db, BID1) == "已完结"
        assert _completion(db, BID3) == "已完结"

        # 仅实际变更的 BID2 落了一条批量记录；不存在对象无记录。
        records = writer.list_records()
        changed_ids = {r.book_id for r in records if r.status == "ok"}
        assert BID2 in changed_ids
        assert MISSING not in changed_ids

        # 列表 / 详情读到批量后的真实值。
        assert reader.get_detail(BID2).base.completion == "已完结"
    finally:
        sched.stop()
    db.close()


def test_batch_preview_then_cancel_writes_nothing(tmp_path: Path):
    """预览后取消：不落库（B1 口径），批量执行只在明确确认后才触发。"""
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    seed_sample(db)
    entry = _entry(tmp_path, db)
    writer = LibraryWriter(db, entry)

    preview = writer.preview_batch([BID2, BID3], "batch_completion", {"completion": "已完结"})
    assert preview.ok_count == 1  # 仅 BID2 有实际变更
    # 未调用 apply_batch：库内 BID2 仍为未完结，无操作记录。
    assert _completion(db, BID2) == "未完结"
    assert writer.list_records() == []
    db.close()
