"""D7 批次 E3 · 云端删除候选分流 + 批量执行 handler 隔离测试。

延续 ``test_d7_e3_delete_service.py`` 的隔离口径：不连真实小蓝 / 缤纷云盘、不使用
真实凭据、不触碰正式资料；全部远端交互经注入内存 mock 传输。覆盖本轮新增闭环：

1. 只读对账报告分流：远端孤立对象（LOCAL_MISSING）身份充分才进预览候选；身份不足
   及其余对账结论一律排除并记依据；纯函数不触达删除传输；
2. ``cloud-delete`` handler：已授权已确认任务逐条执行、进度回流、结果留痕；
   取消请求中断后续条目；部分成功 / 失败 / 不确定不显整批，不伪装闭环；
3. handler 不拼装授权对象或凭证，凭证由 DeleteService 按任务落库记录取回。

本文件为隔离 Mock 演练，不代表真实 Cloudreve v4 / S3 删除协议已验收。
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pytest

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.cloud import (  # noqa: E402
    CloudBackend,
    DeleteCandidate,
    build_delete_handler,
    classify_for_delete,
    TASK_TYPE_CLOUD_DELETE,
)
from ncm2.cloud.base import RemoteObject  # noqa: E402
from ncm2.cloud.reconcile import (  # noqa: E402
    MatchStatus,
    ReconcileItem,
    ReconcileReport,
)
from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.tasks import TaskRepository, TaskStatus  # noqa: E402

# 复用既有 E3 服务层夹具与内存 mock，避免维护两套装配 / 传输。
from test_d7_e3_delete_service import (  # noqa: E402
    MemoryDeleteTransport,
    _authorize_and_confirm,
    _candidate,
    _home_registry,
    _make,
    _seed_remote,
    _snapshot,
)


# ---------------------------------------------------------------- 分流夹具


def _remote_obj(
    key: str,
    *,
    size: int,
    fingerprint: str = "",
    algorithm: str = "sha256",
    etag: str = "etag-1",
    confidence: str = "high",
    version_snapshot: str = "v-1",
) -> RemoteObject:
    return RemoteObject(
        backend="cloudreve", key=key, normalized_path=key, name=key.rsplit("/", 1)[-1],
        size=size, last_modified=datetime.now(timezone.utc),
        fingerprint=fingerprint, fingerprint_algorithm=algorithm, etag=etag,
        identity_confidence=confidence, version_snapshot=version_snapshot,
    )


def _report(items: list[ReconcileItem], backend: str = "cloudreve") -> ReconcileReport:
    summary: dict[str, int] = {}
    for it in items:
        summary[it.status.value] = summary.get(it.status.value, 0) + 1
    return ReconcileReport(
        items=items, summary=summary, incomplete=False, backend=backend,
        generated_at=datetime.now(timezone.utc), local_count=0, remote_count=len(items),
    )


def _item(
    status: MatchStatus,
    *,
    remote: Optional[RemoteObject] = None,
    basis: str = "",
) -> ReconcileItem:
    return ReconcileItem(status=status, basis=basis or status.value, local=None, remote=remote)


# ------------------------------------------------- 1. 候选分流：远端孤立入队


def test_classify_local_missing_identity_complete_eligible() -> None:
    sha = HashService.hash_bytes(b"orphan-me")
    remote = _remote_obj("novel/orphan.txt", size=9, fingerprint=sha)
    plan = classify_for_delete(_report([_item(MatchStatus.LOCAL_MISSING, remote=remote)]),
                               CloudBackend.CLOUDREVE)

    assert len(plan.eligible) == 1
    cand = plan.eligible[0]
    assert isinstance(cand, DeleteCandidate)
    assert cand.snapshot.key == "novel/orphan.txt"
    assert cand.snapshot.version_snapshot == "v-1"
    assert cand.object_count == 1
    # 远端孤立对象本地无记录：不硬挂本地 book_id / file_id。
    assert cand.snapshot.book_id == ""
    assert cand.snapshot.file_id == ""
    # 依据可追溯：标明仅入预览候选、不凭本地无记录自动删除。
    assert "LOCAL_MISSING" in cand.basis
    assert "head 复核" in cand.basis
    assert not plan.excluded


def test_classify_local_missing_insufficient_identity_excluded() -> None:
    # 缺权威版本身份：身份不可对齐，排除。
    no_version = _remote_obj("novel/a.txt", size=8, version_snapshot="")
    # 置信度不确定：同名多对象冲突，排除。
    uncertain = _remote_obj("novel/b.txt", size=8, confidence="uncertain")
    # 大小未知且无 SHA-256：证据不足，排除。
    weak = _remote_obj("novel/c.txt", size=None, fingerprint="", algorithm="")
    plan = classify_for_delete(
        _report([
            _item(MatchStatus.LOCAL_MISSING, remote=no_version),
            _item(MatchStatus.LOCAL_MISSING, remote=uncertain),
            _item(MatchStatus.LOCAL_MISSING, remote=weak),
        ]),
        CloudBackend.CLOUDREVE,
    )
    assert plan.eligible == ()
    assert len(plan.excluded) == 3
    for ex in plan.excluded:
        assert "身份" in ex.basis or "身份证据不足" in ex.basis


def test_classify_other_statuses_excluded_with_reason() -> None:
    remote = _remote_obj("novel/x.txt", size=8, fingerprint=HashService.hash_bytes(b"x"))
    cases = [
        MatchStatus.MATCHED,
        MatchStatus.REMOTE_MISSING,
        MatchStatus.IDENTITY_MISMATCH,
        MatchStatus.INCOMPLETE_METADATA,
        MatchStatus.IDENTITY_CONFLICT,
        MatchStatus.REMOTE_READ_FAILED,
    ]
    plan = classify_for_delete(
        _report([_item(s, remote=remote) for s in cases]),
        CloudBackend.CLOUDREVE,
    )
    assert plan.eligible == ()
    assert len(plan.excluded) == len(cases)
    reasons = {ex.source_status: ex.basis for ex in plan.excluded}
    assert "一致" in reasons[MatchStatus.MATCHED.value]
    assert "上传补缺" in reasons[MatchStatus.REMOTE_MISSING.value]
    assert "身份" in reasons[MatchStatus.IDENTITY_MISMATCH.value]
    assert "元数据" in reasons[MatchStatus.INCOMPLETE_METADATA.value]
    assert "冲突" in reasons[MatchStatus.IDENTITY_CONFLICT.value]
    assert "读取失败" in reasons[MatchStatus.REMOTE_READ_FAILED.value]


def test_build_delete_plan_service_wrapper() -> None:
    """服务层 build_delete_plan 复用同一纯函数分流（只读，不触达传输）。"""
    from ncm2.cloud.delete_service import DeleteService  # noqa: WPS433

    sha = HashService.hash_bytes(b"wrap")
    remote = _remote_obj("novel/wrap.txt", size=4, fingerprint=sha)
    report = _report([_item(MatchStatus.LOCAL_MISSING, remote=remote)])
    plan = DeleteService.build_delete_plan(report, CloudBackend.CLOUDREVE)
    assert plan.backend == "cloudreve"
    assert len(plan.eligible) == 1
    assert plan.eligible[0].snapshot.key == "novel/wrap.txt"


# ------------------------------------------------- 2. handler 闭环


def test_delete_handler_runs_to_success_with_progress(tmp_path: Path) -> None:
    sha = HashService.hash_bytes(b"handler-me")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=8)
    db, svc, _, _, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=8))
    view = svc.enqueue(cand)
    view = svc.preview(view.task_id)
    view = _authorize_and_confirm(svc, view.task_id)

    repo = TaskRepository(db)
    handler = build_delete_handler(svc, repo)
    record = repo.create(
        task_type=TASK_TYPE_CLOUD_DELETE, name="云端删除",
        params={"delete_task_ids": [view.task_id]},
    )
    repo.transition(record.task_id, TaskStatus.QUEUED, message="入队")

    result = handler(record, None)

    assert result["summary"] == "成功 1/1"
    assert result["results"][0]["ok"] is True
    assert result["results"][0]["stage"] == "completed"
    assert result["results"][0]["verify_state"] == "gone"
    done = repo.get(record.task_id)
    assert done.progress_done == 1
    assert done.progress_total == 1
    assert "novel/a.txt" not in transport.objects
    db.close()


def test_delete_handler_partial_success_not_masqueraded(tmp_path: Path) -> None:
    """两条任务：A 闭环完成；B 未授权确认即被服务层 fail-closed 中止。

    汇总必须如实记部分成功（成功 1/2），B 不算成功、不伪装闭环。
    """
    sha_a = HashService.hash_bytes(b"alpha")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha_a, size=5)
    db, svc, _, _, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand_a = _candidate(_snapshot("novel/a.txt", fingerprint=sha_a, size=5))
    view_a = svc.enqueue(cand_a)
    view_a = svc.preview(view_a.task_id)
    view_a = _authorize_and_confirm(svc, view_a.task_id)

    # B：仅入队，不预览 / 授权 / 确认；执行通道应 fail-closed，不触达删除传输。
    cand_b = _candidate(_snapshot("novel/b.txt", fingerprint=HashService.hash_bytes(b"b"), size=3))
    view_b = svc.enqueue(cand_b)

    repo = TaskRepository(db)
    handler = build_delete_handler(svc, repo)
    record = repo.create(
        task_type=TASK_TYPE_CLOUD_DELETE, name="云端删除",
        params={"delete_task_ids": [view_a.task_id, view_b.task_id]},
    )
    repo.transition(record.task_id, TaskStatus.QUEUED, message="入队")

    result = handler(record, None)

    assert result["summary"] == "成功 1/2"
    by_id = {r["delete_task_id"]: r for r in result["results"]}
    assert by_id[view_a.task_id]["ok"] is True
    assert by_id[view_a.task_id]["stage"] == "completed"
    assert by_id[view_b.task_id]["ok"] is False
    assert by_id[view_b.task_id]["stage"] in ("aborted", "failed")
    # B 未授权确认：删除传输只调用了 A，B 键未进入删除调用。
    assert len(transport.deletes) == 1
    assert transport.deletes[0]["key"] == "novel/a.txt"
    db.close()


def test_delete_handler_cancel_interrupts_remaining(tmp_path: Path) -> None:
    sha = HashService.hash_bytes(b"cancel")
    transport = MemoryDeleteTransport()
    _seed_remote(transport, "novel/a.txt", sha=sha, size=6)
    db, svc, _, _, _ = _make(tmp_path, _home_registry(), transports={"cloudreve": transport})

    cand = _candidate(_snapshot("novel/a.txt", fingerprint=sha, size=6))
    view = svc.enqueue(cand)

    repo = TaskRepository(db)
    handler = build_delete_handler(svc, repo)
    record = repo.create(
        task_type=TASK_TYPE_CLOUD_DELETE, name="云端删除",
        params={"delete_task_ids": [view.task_id, view.task_id]},
    )
    repo.transition(record.task_id, TaskStatus.CANCEL_REQUESTED, message="取消请求")

    result = handler(record, None)

    # 取消请求：中断后续条目，不补删；结果为空，删除传输零调用。
    assert result["results"] == []
    assert transport.deletes == []
    db.close()
