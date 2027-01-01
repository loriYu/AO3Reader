"""UV-6 A2：批量逐条重试编排测试（隔离库，不连云端 / 正式资料 / 不执行真实导入）。

覆盖验收清单：

- 多个普通失败任务逐条重试；
- 单项失败不掩盖其余条目结果；
- 不可重试任务（成功 / 已取消 / 活动态 / 不存在）正确跳过；
- 定版 / 版本更新类任务本轮跳过，不创建可执行任务、不以归档写入代替；
- 混合类型批量结果分类齐全；
- 重复选择与无效任务 ID；
- 批量不绕过单任务既有状态 / 审计门禁。

本批不新增常驻线程、定时器或后台循环；测试不启动调度器线程，仅走仓储与服务编排。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.security.audit_service import AuditService
from ncm2.tasks import (
    TaskActionDeniedError,
    TaskActionService,
    TaskRepository,
    TaskScheduler,
    TaskStatus,
)


def _services(tmp_path: Path, audit="default"):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    repo = TaskRepository(db)
    sched = TaskScheduler(repo)
    audit_svc = AuditService(db) if audit == "default" else audit
    svc = TaskActionService(repo, sched, audit=audit_svc)
    return db, repo, sched, svc


def _failed(repo: TaskRepository, params: dict | None = None,
            task_type: str = "echo") -> str:
    rec = repo.create(task_type=task_type, name="失败任务", params=params or {"k": 1})
    repo.record_failure(rec.task_id, code="Boom", message="读取失败 token=abc123")
    return rec.task_id


def _succeeded(repo: TaskRepository) -> str:
    rec = repo.create(task_type="echo", name="成功任务")
    repo.transition(rec.task_id, TaskStatus.QUEUED)
    repo.transition(rec.task_id, TaskStatus.RUNNING)
    repo.finalize(rec.task_id, TaskStatus.SUCCEEDED, "success", "完成")
    return rec.task_id


def _cancelled(repo: TaskRepository) -> str:
    rec = repo.create(task_type="echo", name="已取消任务")
    repo.transition(rec.task_id, TaskStatus.QUEUED)
    repo.transition(rec.task_id, TaskStatus.CANCEL_REQUESTED)
    repo.finalize(rec.task_id, TaskStatus.CANCELLED, "cancelled", "取消")
    return rec.task_id


def _queued(repo: TaskRepository) -> str:
    rec = repo.create(task_type="echo", name="活动任务")
    repo.transition(rec.task_id, TaskStatus.QUEUED)
    return rec.task_id


def _by_id(results: list[dict]) -> dict[str, dict]:
    return {r["task_id"]: r for r in results}


# ---------------------------------------------------------------------------
# 1. 多个普通失败任务逐条重试
# ---------------------------------------------------------------------------

def test_retry_many_retries_multiple_failed(tmp_path: Path):
    _, repo, _, svc = _services(tmp_path)
    ids = [_failed(repo, {"k": i}) for i in range(3)]

    report = svc.retry_many(ids)

    assert report["ok"] is True
    assert report["retried"] == 3
    assert report["failed"] == 0
    assert report["skipped"] == 0
    assert report["merged_tasks"] == 0
    assert report["merged_books"] == 0
    assert len(report["results"]) == 3

    entries = _by_id(report["results"])
    for old_id in ids:
        entry = entries[old_id]
        assert entry["outcome"] == "success"
        assert entry["category"] == "retry"
        new_id = entry["new_task_id"]
        assert new_id and new_id != old_id
        # 旧失败记录保留为历史，新任务入队。
        assert repo.get(old_id).status == TaskStatus.FAILED.value
        assert repo.get(new_id).status == TaskStatus.QUEUED.value

    # 三条新任务 + 三条历史记录，共 6 条。
    assert len(repo.list()) == 6


# ---------------------------------------------------------------------------
# 2. 单项失败不掩盖其余条目
# ---------------------------------------------------------------------------

def test_retry_many_isolated_failure_does_not_mask_others(tmp_path: Path):
    _, repo, sched, svc = _services(tmp_path)
    bad_id = _failed(repo, {"k": 1}, task_type="echo-fail")
    good_id = _failed(repo, {"k": 2}, task_type="echo")

    original_submit = sched.submit

    def failing_submit(*, task_type: str, name: str, **kwargs):
        if task_type == "echo-fail":
            raise RuntimeError("boom: 入队失败")
        return original_submit(task_type=task_type, name=name, **kwargs)

    svc._scheduler.submit = failing_submit  # type: ignore[method-assign]

    report = svc.retry_many([bad_id, good_id])

    assert report["ok"] is False  # 有失败即整体未全部成功
    assert report["failed"] == 1
    assert report["retried"] == 1
    assert report["skipped"] == 0

    entries = _by_id(report["results"])
    bad = entries[bad_id]
    good = entries[good_id]
    assert bad["outcome"] == "failed"
    assert "boom" in bad["reason"]
    assert good["outcome"] == "success"
    assert good["new_task_id"]

    # 失败条目未产生新任务；成功条目新任务已入队。
    assert repo.get(bad_id).status == TaskStatus.FAILED.value
    assert repo.get(good_id).status == TaskStatus.FAILED.value
    assert len(repo.list()) == 3  # 两条历史 + 一条新任务


# ---------------------------------------------------------------------------
# 3. 不可重试任务正确跳过
# ---------------------------------------------------------------------------

def test_retry_many_skips_unretryable_records(tmp_path: Path):
    _, repo, _, svc = _services(tmp_path)
    succ_id = _succeeded(repo)
    canc_id = _cancelled(repo)
    queued_id = _queued(repo)
    missing_id = "nonexistent-task-id"

    report = svc.retry_many([succ_id, canc_id, queued_id, missing_id])

    assert report["ok"] is True
    assert report["retried"] == 0
    assert report["failed"] == 0
    assert report["skipped"] == 4

    entries = _by_id(report["results"])
    assert entries[succ_id]["category"] == "unavailable"
    assert "succeeded" in entries[succ_id]["reason"]
    assert entries[canc_id]["category"] == "unavailable"
    assert "cancelled" in entries[canc_id]["reason"]
    assert entries[queued_id]["category"] == "unavailable"
    assert "queued" in entries[queued_id]["reason"]
    assert entries[missing_id]["category"] == "invalid"
    assert entries[missing_id]["reason"] == "任务记录不存在"

    # 未产生任何新任务。
    assert len(repo.list()) == 3


# ---------------------------------------------------------------------------
# 4. 定版 / 版本更新类本轮跳过，不创建可执行任务
# ---------------------------------------------------------------------------

def test_retry_many_skips_version_update_no_new_task(tmp_path: Path):
    _, repo, sched, svc = _services(tmp_path)

    # N1 真实类型值 version_update；载荷分别模拟批量 items 结构与单本留版结构。
    items_id = _failed(
        repo,
        {"items": [{"book_id": "b1", "keep_file_id": "k1", "drop_file_ids": ["d1"]}]},
        task_type="version_update",
    )
    single_id = _failed(
        repo,
        {"book_id": "b2", "title": "两本", "keep_file_id": "k2", "drop_file_id": "d2"},
        task_type="version_update",
    )

    submitted: list[str] = []
    original_submit = sched.submit

    def spy_submit(*, task_type: str, name: str, **kwargs):
        submitted.append(task_type)
        return original_submit(task_type=task_type, name=name, **kwargs)

    svc._scheduler.submit = spy_submit  # type: ignore[method-assign]

    report = svc.retry_many([items_id, single_id])

    assert report["ok"] is True
    assert report["retried"] == 0
    assert report["failed"] == 0
    assert report["skipped"] == 2
    assert report["merged_tasks"] == 0
    assert report["merged_books"] == 0

    entries = _by_id(report["results"])
    for entry in (entries[items_id], entries[single_id]):
        assert entry["category"] == "version_update"
        assert entry["outcome"] == "skipped"
        assert entry["reason"] == "定版合并链路尚未迁入 N2"
        assert "new_task_id" not in entry

    # 定版条目未提交任何新任务，也未以归档写入代替。
    assert submitted == []
    assert len(repo.list()) == 2
    assert all(
        repo.get(t).status == TaskStatus.FAILED.value for t in (items_id, single_id)
    )


def test_retry_many_does_not_misjudge_normal_tasks_as_version_update(tmp_path: Path):
    _, repo, _, svc = _services(tmp_path)
    # 普通任务即便携带近似字段（通用 items 列表、book_id、keep_file_id 同名键），
    # 只要类型不是 N1 真实 version_update，仍按普通任务正常重试，不靠载荷名反推。
    normal_id = _failed(
        repo,
        {
            "items": [{"book_id": "b1", "keep_file_id": "k1", "note": "通用批量载荷"}],
            "book_id": "b1",
            "keep_file_id": "k1",
            "content_ids": ["c1", "c2"],
        },
        task_type="merge",
    )

    report = svc.retry_many([normal_id])

    assert report["retried"] == 1
    assert report["skipped"] == 0
    assert report["failed"] == 0
    assert report["results"][0]["category"] == "retry"


# ---------------------------------------------------------------------------
# 5. 混合类型批量结果分类齐全
# ---------------------------------------------------------------------------

def test_retry_many_mixed_batch_results(tmp_path: Path):
    _, repo, _, svc = _services(tmp_path)
    ok_id = _failed(repo, {"k": 1})
    vup_id = _failed(
        repo, {"items": [{"book_id": "b", "keep_file_id": "k"}]},
        task_type="version_update",
    )
    succ_id = _succeeded(repo)
    missing_id = "ghost-id"

    report = svc.retry_many([ok_id, vup_id, succ_id, missing_id])

    assert report["retried"] == 1
    assert report["failed"] == 0
    assert report["skipped"] == 3
    assert report["ok"] is True

    entries = _by_id(report["results"])
    assert entries[ok_id]["category"] == "retry"
    assert entries[vup_id]["category"] == "version_update"
    assert entries[succ_id]["category"] == "unavailable"
    assert entries[missing_id]["category"] == "invalid"


# ---------------------------------------------------------------------------
# 6. 重复选择与无效任务 ID
# ---------------------------------------------------------------------------

def test_retry_many_duplicate_and_empty_ids(tmp_path: Path):
    _, repo, _, svc = _services(tmp_path)
    ok_id = _failed(repo, {"k": 1})

    report = svc.retry_many([ok_id, ok_id, "", None, "   "])

    assert report["retried"] == 1
    assert report["failed"] == 0
    # 重复 1 + 空串 1 + None 1 + 空白 1 = 4 条跳过。
    assert report["skipped"] == 4
    assert len(report["results"]) == 5

    entries = _by_id(report["results"])
    dup = [r for r in report["results"] if r["task_id"] == ok_id]
    assert len(dup) == 2
    assert dup[0]["outcome"] == "success"
    assert dup[1]["reason"] == "重复选择，本批已处理"

    empty_entries = [r for r in report["results"] if r["task_id"] == ""]
    assert len(empty_entries) == 3
    assert all(r["reason"] == "任务标识为空" for r in empty_entries)


# ---------------------------------------------------------------------------
# 7. 批量不绕过单任务既有门禁（审计 fail-closed / 状态门禁）
# ---------------------------------------------------------------------------

def test_retry_many_audit_missing_fails_closed_no_new_task(tmp_path: Path):
    _, repo, _, svc = _services(tmp_path, audit=None)
    ids = [_failed(repo, {"k": i}) for i in range(2)]

    report = svc.retry_many(ids)

    # 审计未装配：两条均被门禁拒绝，不得留下可放行任务。
    assert report["ok"] is False
    assert report["retried"] == 0
    assert report["failed"] == 2
    assert report["skipped"] == 0

    assert report["results"], "拒绝结果列表不能为空"
    for entry in report["results"]:
        assert entry["outcome"] == "failed"
        assert "审计服务未装配" in entry["reason"]

    assert len(repo.list()) == 2
    assert all(repo.get(t).status == TaskStatus.FAILED.value for t in ids)


def test_retry_many_status_gate_still_applied(tmp_path: Path):
    _, repo, _, svc = _services(tmp_path)
    succ_id = _succeeded(repo)
    # 单条门禁：成功任务直接重试同样拒绝。
    with pytest.raises(TaskActionDeniedError):
        svc.retry_failed(succ_id)

    # 批量口径：成功任务记跳过，不触发重试。
    report = svc.retry_many([succ_id])
    assert report["results"][0]["category"] == "unavailable"
    assert len(repo.list()) == 1


# ---------------------------------------------------------------------------
# 8. 单条异常按阶段隔离：读取 / 参数 / 分类 / 状态异常不掩盖后续条目
# ---------------------------------------------------------------------------

def _assert_summary_matches_results(report: dict) -> None:
    """汇总三类计数必须与 results 实际条目严格一致。"""
    assert len(report["results"]) == (
        report["retried"] + report["failed"] + report["skipped"]
    )
    by_outcome = {"success": 0, "failed": 0, "skipped": 0}
    for entry in report["results"]:
        by_outcome[entry["outcome"]] += 1
    assert report["retried"] == by_outcome["success"]
    assert report["failed"] == by_outcome["failed"]
    assert report["skipped"] == by_outcome["skipped"]


def test_retry_many_repo_get_error_isolated(tmp_path: Path):
    _, repo, _, svc = _services(tmp_path)
    bad_id = _failed(repo, {"k": 1})
    good_id = _failed(repo, {"k": 2})

    original_get = repo.get

    def spy_get(task_id: str):
        if task_id == bad_id:
            raise RuntimeError("connection down")
        return original_get(task_id)

    svc._repo.get = spy_get  # type: ignore[method-assign]

    report = svc.retry_many([bad_id, good_id])

    assert report["failed"] == 1
    assert report["retried"] == 1
    assert report["skipped"] == 0
    _assert_summary_matches_results(report)

    entries = _by_id(report["results"])
    bad, good = entries[bad_id], entries[good_id]
    assert bad["outcome"] == "failed"
    assert bad["phase"] == "read_record"
    assert "connection down" in bad["reason"]
    assert good["outcome"] == "success"
    # 后续任务未被异常中断，新任务已登记。
    assert good["new_task_id"]
    assert repo.get(good_id).status == TaskStatus.FAILED.value


def test_retry_many_params_error_isolated(tmp_path: Path):
    _, repo, _, svc = _services(tmp_path)
    bad_id = _failed(repo, {"k": 1})
    good_id = _failed(repo, {"k": 2})

    original_params = repo.params

    def spy_params(record):
        if record.task_id == bad_id:
            raise RuntimeError("params decode failed")
        return original_params(record)

    svc._repo.params = spy_params  # type: ignore[method-assign]

    report = svc.retry_many([bad_id, good_id])

    assert report["failed"] == 1
    assert report["retried"] == 1
    _assert_summary_matches_results(report)

    entries = _by_id(report["results"])
    assert entries[bad_id]["outcome"] == "failed"
    assert entries[bad_id]["phase"] == "read_params"
    assert "params decode failed" in entries[bad_id]["reason"]
    assert entries[good_id]["outcome"] == "success"


def test_retry_many_classify_and_status_error_isolated(tmp_path: Path):
    from ncm2.tasks.models import TaskRecord

    db, repo, _, svc = _services(tmp_path)
    classify_id = _failed(repo, {"k": 1})
    status_id = _failed(repo, {"k": 2})
    good_id = _failed(repo, {"k": 3})

    # 分类阶段抛错。
    original_classify = svc._is_version_update

    def spy_classify(record, params):
        if record.task_id == classify_id:
            raise RuntimeError("classify boom")
        return original_classify(record, params)

    svc._is_version_update = spy_classify  # type: ignore[method-assign]

    # 状态阶段：把一条记录状态改成非法枚举值。
    with db.session() as s:
        row = s.get(TaskRecord, status_id)
        row.status = "bogus_status"

    report = svc.retry_many([classify_id, status_id, good_id])

    assert report["failed"] == 2
    assert report["retried"] == 1
    assert report["skipped"] == 0
    _assert_summary_matches_results(report)

    entries = _by_id(report["results"])
    assert entries[classify_id]["outcome"] == "failed"
    assert entries[classify_id]["phase"] == "classify"
    assert "classify boom" in entries[classify_id]["reason"]
    assert entries[status_id]["outcome"] == "failed"
    assert entries[status_id]["phase"] == "status_check"
    assert entries[good_id]["outcome"] == "success"


def test_retry_many_mixed_failures_summary_and_outcome_consistent(tmp_path: Path):
    _, repo, _, svc = _services(tmp_path)
    get_bad = _failed(repo, {"k": 1})
    params_bad = _failed(repo, {"k": 2})
    good_id = _failed(repo, {"k": 3})
    missing_id = "ghost-id"

    original_get = repo.get
    original_params = repo.params

    def spy_get(task_id: str):
        if task_id == get_bad:
            raise RuntimeError("get boom")
        return original_get(task_id)

    def spy_params(record):
        if record.task_id == params_bad:
            raise RuntimeError("params boom")
        return original_params(record)

    svc._repo.get = spy_get  # type: ignore[method-assign]
    svc._repo.params = spy_params  # type: ignore[method-assign]

    report = svc.retry_many([get_bad, params_bad, good_id, missing_id])

    assert report["failed"] == 2
    assert report["retried"] == 1
    assert report["skipped"] == 1
    _assert_summary_matches_results(report)

    # 所有失败条目必须带阶段与原因，不得伪装成 skipped / success。
    for entry in report["results"]:
        if entry["outcome"] == "failed":
            assert entry["phase"]
            assert entry["reason"]
            assert entry["category"] == "retry"
        elif entry["outcome"] == "success":
            assert entry["new_task_id"]
        else:
            assert entry["reason"]

    entries = _by_id(report["results"])
    assert entries[get_bad]["phase"] == "read_record"
    assert entries[params_bad]["phase"] == "read_params"
    assert entries[good_id]["outcome"] == "success"
    assert entries[missing_id]["category"] == "invalid"


# ---------------------------------------------------------------------------
# 9. 批量失败条目异常原因脱敏（沿用既有 redact，不另造规则）
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "message, secret, expect_redacted",
    [
        ("读取失败 token=secret123", "secret123", True),
        ("读取失败 password=secret456", "secret456", True),
        ("读取失败 secret_key=secret789", "secret789", True),
        ("读取失败：归档包损坏，无凭据", None, False),
    ],
)
def test_retry_many_failed_reason_redacted(
    tmp_path: Path, message: str, secret: str | None, expect_redacted: bool
):
    _, repo, _, svc = _services(tmp_path)
    bad_id = _failed(repo, {"k": 1})
    good_id = _failed(repo, {"k": 2})

    original_get = repo.get

    def spy_get(task_id: str):
        if task_id == bad_id:
            raise RuntimeError(message)
        return original_get(task_id)

    svc._repo.get = spy_get  # type: ignore[method-assign]

    report = svc.retry_many([bad_id, good_id])

    assert report["failed"] == 1
    assert report["retried"] == 1
    assert report["skipped"] == 0
    _assert_summary_matches_results(report)

    entries = _by_id(report["results"])
    bad, good = entries[bad_id], entries[good_id]

    # 仍然是失败，阶段与异常类型必须保留。
    assert bad["outcome"] == "failed"
    assert bad["phase"] == "read_record"
    assert "RuntimeError" in bad["reason"]
    assert "[read_record]" in bad["reason"]

    if expect_redacted:
        # 原始秘密不得出现在返回原因中，对应位置由 <redacted> 替换。
        assert secret not in bad["reason"]
        assert "<redacted>" in bad["reason"]
    else:
        # 普通错误文本保持可读，不被误插占位。
        assert "归档包损坏" in bad["reason"]
        assert "<redacted>" not in bad["reason"]

    # 后续普通任务仍正常重试。
    assert good["outcome"] == "success"
    assert good["new_task_id"]
    assert repo.get(good_id).status == TaskStatus.FAILED.value
