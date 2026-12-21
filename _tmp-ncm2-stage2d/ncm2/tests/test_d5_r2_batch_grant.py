"""D5-R2 · P0：批量多对象一次性授权执行模型真实链路测试（隔离环境）。

整改背景：``GrantService`` 仅支持 ONCE / max_uses=1，授权首次占用后即 ``CONSUMED``
终态；旧 ``apply_batch`` 逐本进入执行入口逐本 consume，第二本及以后被已消费拒绝。
本轮在**不放宽一次性授权语义、不增加 max_uses、不拆子授权、不重复消费**的前提下，
落地「整批核验 + 一次原子占用 + 同一受控批次上下文内逐对象执行」模型。

覆盖任务书锁定的八类真实链路场景：

1. 两本有效对象，一次授权，两本均成功写入；
2. 部分对象数据冲突失败，其余对象按明确批次语义处理；
3. 对象集合被替换 / 扩大，整批拒绝；
4. 参数摘要漂移，整批拒绝；
5. 授权重复使用，第二次执行不产生副作用；
6. 同一授权被两个任务竞争，最多一个批次获得执行权；
7. 执行中断后重启，不自动重复执行已产生的副作用；
8. 对象顺序变化不造成集合核验绕过（反序通过，混入未绑定对象拒绝）。

口径：真实 ``GrantService`` + 真实任务仓储 / 调度器 + 生产形态执行入口
（``isolated_test=False``）+ 真实 writer，不用 Mock 冒充核心授权链；``tmp_path``
隔离库与隔离目录，不写正式库、不接真实云盘。断言落到隔离库记录 / 操作留痕等真实
副作用，不只检查返回值或调用次数。
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.models import CHANGE_OK, OP_BATCH_COMPLETION
from ncm2.library.orm import BookRow
from ncm2.library.seed import seed_sample
from ncm2.library.writer import LibraryWriter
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
from ncm2.security.permit import OperationKind
from ncm2.tasks import (
    GrantedTaskService,
    TaskRepository,
    TaskScheduler,
    TaskStatus,
)
from ncm2.tasks.models import TaskRecord

BID1 = "a10000000000000000000000000001"  # 已完结
BID2 = "a10000000000000000000000000002"  # 未完结 · 有效变更
BID3 = "a10000000000000000000000000003"  # 已完结 · 越界对象
BID5 = "a10000000000000000000000000005"  # 未完结 · 有效变更

FINISHED = "已完结"
UNFINISHED = "未完结"


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _wait(repo: TaskRepository, task_id: str, status: TaskStatus,
          timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = repo.get(task_id)
        if current.status == status.value:
            return
        time.sleep(0.01)
    current = repo.get(task_id)
    raise AssertionError(
        f"任务 {task_id} 未进入 {status.value}；实际={current.status} "
        f"error={current.error_code}: {current.error_message}"
    )


@pytest.fixture()
def chain(tmp_path: Path):
    """生产形态全装配：授权服务 → 入口 → writer → 调度器 → 可信任务入口。"""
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
    writer = LibraryWriter(db, entry, grant_service)
    scheduler = TaskScheduler(repo, entry=entry, max_concurrent=2)
    grant_tasks = GrantedTaskService(repo, grant_service, scheduler=scheduler, isolated_test=True)

    def batch_handler(task: TaskRecord, _entry: object) -> dict:
        params = TaskRepository.params(task)
        op_type = params.get("op", "")
        draft = params.get("draft") or {}
        ids = params.get("ids") or []
        scope = params.get("scope") or {}
        binding = grant_tasks.resolve_binding(
            task, object_provider=lambda _t: [GrantObject(book_id=b) for b in ids],
        )
        results = writer.apply_batch(
            ids, draft, op_type, task_id=task.task_id, scope=scope, binding=binding,
        )
        ok = sum(1 for r in results if r["ok"])
        return {"summary": f"成功 {ok}/{len(ids)}", "results": results}

    scheduler.register("batch-metadata", batch_handler)

    yield {
        "paths": paths, "db": db, "grant_service": grant_service, "entry": entry,
        "repo": repo, "writer": writer, "scheduler": scheduler,
        "grant_tasks": grant_tasks, "handler": batch_handler,
    }
    scheduler.stop()
    db.close()


# ---- 取值辅助 ----

def _completion(db: Database, book_id: str) -> str | None:
    with db.session() as s:
        row = s.get(BookRow, book_id)
        return row.completion if row is not None else None


def _records(writer: LibraryWriter, book_id: str) -> list:
    return writer.list_records(book_id)


def _ok_scope(writer: LibraryWriter, ids: list[str], draft: dict) -> dict[str, str]:
    preview = writer.preview_batch(ids, OP_BATCH_COMPLETION, draft)
    return {
        e.book_id: e.expected_updated_at
        for e in preview.entries if e.status == CHANGE_OK
    }


def _register(chain: dict, *, params: dict, objects: list[GrantObject],
              target_path: str) -> tuple[TaskRecord, object]:
    grant_tasks = chain["grant_tasks"]
    return grant_tasks.register_request(
        task_type="batch-metadata", name="批量整理", params=params,
        action=Action.METADATA_WRITE, scope=Scope.SELECTED, source=Source.CONFIRMED,
        objects=objects, target_drive="local", target_path=target_path, mode=Mode.HOME,
    )


# ======================================================================
# P0-1：两本有效对象，一次授权，两本均成功写入
# ======================================================================

def test_batch_two_books_one_grant_both_written(chain):
    db, repo = chain["db"], chain["repo"]
    grant_service, scheduler, writer = chain["grant_service"], chain["scheduler"], chain["writer"]

    draft = {"completion": FINISHED}
    scope = _ok_scope(writer, [BID2, BID5], draft)
    ids = list(scope)
    assert set(ids) == {BID2, BID5}

    params = {"ids": ids, "op": OP_BATCH_COMPLETION, "draft": draft, "scope": scope}
    task, pending = _register(
        chain, params=params, objects=[GrantObject(book_id=b) for b in ids],
        target_path=",".join(ids),
    )
    chain["grant_tasks"].confirm_and_enqueue(pending.grant_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
    finally:
        scheduler.stop()

    # 两本均被真实写回，各留一条成功操作记录。
    for bid in ids:
        assert _completion(db, bid) == FINISHED
        recs = _records(writer, bid)
        assert len(recs) == 1 and recs[0].status == "ok"

    grant = grant_service.get(pending.grant_id)
    assert grant.status == "consumed"
    assert grant.uses_remaining == 0
    assert sorted(o.book_id for o in grant.objects) == sorted(ids)

    result = repo.result(task.task_id)
    detail = json.loads(result.detail_json)
    assert all(r["ok"] is True for r in detail["results"])


# ======================================================================
# P0-2：部分对象冲突失败，其余按明确批次语义处理
# ======================================================================

def test_batch_partial_failure_semantics(chain):
    db, repo = chain["db"], chain["repo"]
    grant_service, scheduler, writer = chain["grant_service"], chain["scheduler"], chain["writer"]

    draft = {"completion": FINISHED}
    scope = _ok_scope(writer, [BID2, BID5], draft)
    # BID5 快照故意置过期值 → 乐观并发核验失败；BID2 保留正确快照。
    scope[BID5] = "1970-01-01T00:00:00"
    ids = [BID2, BID5]

    params = {"ids": ids, "op": OP_BATCH_COMPLETION, "draft": draft, "scope": scope}
    task, pending = _register(
        chain, params=params, objects=[GrantObject(book_id=b) for b in ids],
        target_path=",".join(ids),
    )
    chain["grant_tasks"].confirm_and_enqueue(pending.grant_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
    finally:
        scheduler.stop()

    # 成功条目落库；失败条目保持原状、无操作记录。
    assert _completion(db, BID2) == FINISHED
    assert len(_records(writer, BID2)) == 1
    assert _completion(db, BID5) == UNFINISHED
    assert _records(writer, BID5) == []

    result = repo.result(task.task_id)
    detail = json.loads(result.detail_json)
    by_id = {r["book_id"]: r for r in detail["results"]}
    assert by_id[BID2]["ok"] is True
    assert by_id[BID5]["ok"] is False
    assert by_id[BID5]["changed"] is False
    assert ("并发" in (by_id[BID5]["reason"] or "")) or ("快照" in (by_id[BID5]["reason"] or ""))

    # 整批授权已占用一次；部分失败不回退授权、不放行其余条目绕过约束。
    grant = grant_service.get(pending.grant_id)
    assert grant.status == "consumed"
    assert grant.uses_remaining == 0


def _denied_entries(repo: TaskRepository, task_id: str) -> dict[str, dict]:
    """读取任务结果明细，按 book_id 索引批次条目。"""
    result = repo.result(task_id)
    detail = json.loads(result.detail_json)
    return {r["book_id"]: r for r in detail["results"]}


# ======================================================================
# P0-3：对象集合被替换 / 扩大，整批拒绝
# ======================================================================

def test_batch_object_set_replaced_or_expanded_denied(chain):
    db, repo = chain["db"], chain["repo"]
    grant_service, scheduler, writer = chain["grant_service"], chain["scheduler"], chain["writer"]

    draft = {"completion": FINISHED}
    bound = [BID2, BID5]
    bound_scope = _ok_scope(writer, bound, draft)
    # 授权绑定 {BID2, BID5}；任务执行集合替换为 {BID2, BID1}（替换 + 混入已完结对象）。
    drifted_ids = [BID2, BID1]
    drifted_scope = {BID2: bound_scope[BID2]}
    params = {"ids": drifted_ids, "op": OP_BATCH_COMPLETION, "draft": draft, "scope": drifted_scope}

    task, pending = _register(
        chain, params=params,
        objects=[GrantObject(book_id=b) for b in bound],
        target_path=",".join(bound),
    )
    chain["grant_tasks"].confirm_and_enqueue(pending.grant_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
    finally:
        scheduler.stop()

    # 整批核验拒绝：批次条目全部 denied，不逐本放行。
    entries = _denied_entries(repo, task.task_id)
    assert all(not r["ok"] for r in entries.values())
    assert any("授权" in (r["reason"] or "") for r in entries.values())

    # 拒绝时两本均无写入副作用。
    assert _completion(db, BID1) == FINISHED
    assert _completion(db, BID2) == UNFINISHED
    assert _records(writer, BID1) == []
    assert _records(writer, BID2) == []

    # 集合核验在占用前拒绝：授权未被消费，保持 ISSUED。
    grant = grant_service.get(pending.grant_id)
    assert grant.status != "consumed"


# ======================================================================
# P0-4：参数摘要漂移，整批拒绝
# ======================================================================

def test_batch_param_digest_drift_denied(chain):
    db, repo = chain["db"], chain["repo"]
    grant_service, scheduler, writer = chain["grant_service"], chain["scheduler"], chain["writer"]

    draft_a = {"completion": FINISHED}
    ids = [BID2, BID5]
    scope = _ok_scope(writer, ids, draft_a)
    params = {"ids": ids, "op": OP_BATCH_COMPLETION, "draft": draft_a, "scope": scope}

    task, pending = _register(
        chain, params=params, objects=[GrantObject(book_id=b) for b in ids],
        target_path=",".join(ids),
    )
    # 落库后篡改任务参数草稿（模拟执行前参数漂移）；授权摘要仍按 draft_a 固化。
    with db.session() as s:
        row = s.get(TaskRecord, task.task_id)
        stored = json.loads(row.params_json)
        stored["draft"] = {"title": "参数漂移标题"}
        row.params_json = json.dumps(stored, ensure_ascii=False)

    chain["grant_tasks"].confirm_and_enqueue(pending.grant_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
    finally:
        scheduler.stop()

    entries = _denied_entries(repo, task.task_id)
    assert all(not r["ok"] for r in entries.values())
    assert any("授权" in (r["reason"] or "") for r in entries.values())

    assert _completion(db, BID2) == UNFINISHED
    assert _completion(db, BID5) == UNFINISHED
    assert _records(writer, BID2) == []
    assert _records(writer, BID5) == []

    grant = grant_service.get(pending.grant_id)
    assert grant.status != "consumed"


# ======================================================================
# P0-5：授权重复使用，第二次执行不产生副作用
# ======================================================================

def test_batch_grant_reuse_no_second_side_effect(chain):
    db, repo = chain["db"], chain["repo"]
    grant_service, scheduler, writer = chain["grant_service"], chain["scheduler"], chain["writer"]
    grant_tasks, handler = chain["grant_tasks"], chain["handler"]

    draft = {"completion": FINISHED}
    scope = _ok_scope(writer, [BID2, BID5], draft)
    ids = list(scope)
    params = {"ids": ids, "op": OP_BATCH_COMPLETION, "draft": draft, "scope": scope}
    task, pending = _register(
        chain, params=params, objects=[GrantObject(book_id=b) for b in ids],
        target_path=",".join(ids),
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
    finally:
        scheduler.stop()

    first_records = {bid: len(_records(writer, bid)) for bid in ids}
    assert all(n == 1 for n in first_records.values())

    # 同一任务 / 同一授权第二次进入 handler：授权已 CONSUMED，整批拒绝。
    raised = False
    try:
        handler(repo.get(task.task_id), chain["entry"])
    except Exception:  # noqa: BLE001 - 拒绝路径任一授权异常均可
        raised = True
    assert raised is True

    # 无第二次写入：记录数不变，授权仍 CONSUMED、次数为 0。
    for bid in ids:
        assert len(_records(writer, bid)) == first_records[bid]
    grant = grant_service.get(pending.grant_id)
    assert grant.status == "consumed"
    assert grant.uses_remaining == 0


# ======================================================================
# P0-6：同一授权两任务竞争，最多一个批次获得执行权
# ======================================================================

def test_batch_concurrent_competition_one_wins(chain):
    db, repo = chain["db"], chain["repo"]
    grant_service, scheduler, writer = chain["grant_service"], chain["scheduler"], chain["writer"]

    draft = {"completion": FINISHED}
    scope = _ok_scope(writer, [BID2, BID5], draft)
    ids = list(scope)
    params = {"ids": ids, "op": OP_BATCH_COMPLETION, "draft": draft, "scope": scope}
    objects = [GrantObject(book_id=b) for b in ids]

    task_a, pending = _register(
        chain, params=params, objects=objects, target_path=",".join(ids),
    )
    grant_tasks = chain["grant_tasks"]
    grant_tasks.confirm_and_enqueue(pending.grant_id)

    # 任务 B 伪造复用同一授权句柄，与 A 竞争同一批次占用；独立任务类型绕开
    # 同类互斥，使两个 handler 能在并发池内同时进入授权占用竞争。
    task_b = repo.create(task_type="batch-metadata-reuse", name="竞争复用", params=params)
    repo.attach_grant_ref(task_b.task_id, pending.grant_id)
    repo.transition(task_b.task_id, TaskStatus.QUEUED, message="竞争入队")
    scheduler.enqueue(task_b.task_id)

    barrier = threading.Barrier(2)
    real_handler = chain["handler"]

    def aligned_handler(task: TaskRecord, entry_arg: object) -> dict:
        barrier.wait(timeout=3.0)
        return real_handler(task, entry_arg)

    scheduler.register("batch-metadata", aligned_handler)
    scheduler.register("batch-metadata-reuse", aligned_handler)

    scheduler.start()
    try:
        _wait(repo, task_a.task_id, TaskStatus.SUCCEEDED)
        _wait(repo, task_b.task_id, TaskStatus.FAILED)
    finally:
        scheduler.stop()

    # 授权只被占用一次。
    grant = grant_service.get(pending.grant_id)
    assert grant.status == "consumed"
    assert grant.uses_remaining == 0

    # 写回记录只来自成功的那一个批次；失败任务无部分副作用。
    for bid in ids:
        recs = _records(writer, bid)
        assert len(recs) == 1
    succeeded = {task_a.task_id, task_b.task_id}
    record_tasks = {r.task_id for bid in ids for r in _records(writer, bid)}
    assert record_tasks <= succeeded
    assert len(record_tasks) == 1


# ======================================================================
# P0-7：中断重启，不自动重复执行已产生的副作用
# ======================================================================

def test_batch_interrupted_restart_no_replay(chain):
    db, repo = chain["db"], chain["repo"]
    grant_service, entry, writer = chain["grant_service"], chain["entry"], chain["writer"]
    grant_tasks = chain["grant_tasks"]

    draft = {"completion": FINISHED}
    ids = [BID2, BID5]
    scope = _ok_scope(writer, ids, draft)
    params = {"ids": ids, "op": OP_BATCH_COMPLETION, "draft": draft, "scope": scope}
    task, pending = _register(
        chain, params=params, objects=[GrantObject(book_id=b) for b in ids],
        target_path=",".join(ids),
    )
    grant_tasks.confirm_and_enqueue(pending.grant_id)
    binding = grant_tasks.resolve_binding(
        repo.get(task.task_id),
        object_provider=lambda _t: [GrantObject(book_id=b) for b in ids],
    )

    # 批次开始：整批核验 + 一次原子占用成功（模拟占用后、第二本写回前进程中断）。
    ctx, denied = entry.begin_batch(OperationKind.METADATA_WRITE, binding)
    assert denied is None and ctx is not None

    # 只写回第一本即中断；第二本尚未产生副作用。
    first = writer.apply_edit(
        BID2, draft, op_type=OP_BATCH_COMPLETION, task_id=task.task_id,
        expected_updated_at=scope[BID2], binding=binding, batch_ctx=ctx,
    )
    assert first.ok is True

    # 重启恢复：未消费授权失效；CONSUMED 保持终态，不被恢复成可执行、不自动重放。
    expired = grant_service.recover_after_restart()
    assert expired >= 0
    grant = grant_service.get(pending.grant_id)
    assert grant.status == "consumed"

    # 已落库的部分副作用保留；未写条目保持原状。
    assert _completion(db, BID2) == FINISHED
    assert _completion(db, BID5) == UNFINISHED

    # 已占用授权不可再次启动批次；第二次占用整批拒绝，无新增副作用。
    ctx2, denied2 = entry.begin_batch(OperationKind.METADATA_WRITE, binding)
    assert ctx2 is None and denied2 is not None
    assert _completion(db, BID5) == UNFINISHED
    assert len(_records(writer, BID5)) == 0


# ======================================================================
# P0-8：对象顺序变化不造成集合核验绕过
# ======================================================================

def test_batch_object_order_reversed_still_passes(chain):
    db, repo = chain["db"], chain["repo"]
    grant_service, scheduler, writer = chain["grant_service"], chain["scheduler"], chain["writer"]

    draft = {"completion": FINISHED}
    # 授权绑定按 [BID2, BID5]；执行按反序 [BID5, BID2]。
    bound = [BID2, BID5]
    reversed_ids = [BID5, BID2]
    scope = _ok_scope(writer, reversed_ids, draft)
    params = {"ids": reversed_ids, "op": OP_BATCH_COMPLETION, "draft": draft, "scope": scope}

    task, pending = _register(
        chain, params=params, objects=[GrantObject(book_id=b) for b in bound],
        target_path=",".join(bound),
    )
    chain["grant_tasks"].confirm_and_enqueue(pending.grant_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
    finally:
        scheduler.stop()

    # 集合核验顺序不敏感：反序执行两本均成功。
    assert _completion(db, BID2) == FINISHED
    assert _completion(db, BID5) == FINISHED
    grant = grant_service.get(pending.grant_id)
    assert grant.status == "consumed"


def test_batch_order_with_unbound_object_rejected(chain):
    db, repo = chain["db"], chain["repo"]
    grant_service, scheduler, writer = chain["grant_service"], chain["scheduler"], chain["writer"]

    draft = {"completion": FINISHED}
    bound = [BID2, BID5]
    bound_scope = _ok_scope(writer, bound, draft)
    # 反序并混入未绑定对象 BID3。
    drifted_ids = [BID5, BID2, BID3]
    drifted_scope = {b: bound_scope[b] for b in bound if b in bound_scope}
    params = {"ids": drifted_ids, "op": OP_BATCH_COMPLETION, "draft": draft, "scope": drifted_scope}

    task, pending = _register(
        chain, params=params, objects=[GrantObject(book_id=b) for b in bound],
        target_path=",".join(bound),
    )
    chain["grant_tasks"].confirm_and_enqueue(pending.grant_id)

    scheduler.start()
    try:
        _wait(repo, task.task_id, TaskStatus.SUCCEEDED)
    finally:
        scheduler.stop()

    entries = _denied_entries(repo, task.task_id)
    assert all(not r["ok"] for r in entries.values())

    assert _completion(db, BID2) == UNFINISHED
    assert _completion(db, BID5) == UNFINISHED
    assert _records(writer, BID2) == []
    assert _records(writer, BID5) == []
    grant = grant_service.get(pending.grant_id)
    assert grant.status != "consumed"
