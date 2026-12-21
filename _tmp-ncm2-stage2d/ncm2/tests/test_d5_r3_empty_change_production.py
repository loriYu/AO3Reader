"""D5-R3 · 生产形态空变更缺失 binding 的 fail-closed 真实链路测试（隔离环境）。

整改背景：D5-R2 空变更分支仅在 ``binding is not None`` 时做只读核验，``binding=None``
时直接返回 ``success(changed=False)``，未区分生产形态与隔离测试形态，与“生产形态无绑定
快照 fail-closed”的声明不一致。

本轮收口口径：

- 生产形态（``isolated_test=False``、已装配授权服务）：空变更也必须持持久化绑定并先做
  只读核验（``verify_grant_only``，不占用 ONCE 授权）；缺绑定 / 伪造 / 撤销 / 过期 /
  摘要漂移一律拒绝，零写入、零留痕；
- 有效空变更不消费授权，授权保持 ``ISSUED``、``uses_remaining=1``；
- 仅显式隔离测试形态（``entry.legacy_chain_allowed=True``）保留旧无绑定兼容行为；
- writer 不凭 ``binding is None`` 推断当前形态；批量路径在生产形态缺绑定时整批拒绝。

口径：真实 ``GrantService`` + 真实 writer + 真实 ``ProtectedOperationEntry``
（``isolated_test=False``）+ 真实任务仓储 / 可信任务入口，``tmp_path`` 隔离库，
不写正式库、不接真实云盘；断言落到隔离库记录 / 操作留痕 / 授权终态等真实副作用。
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.models import OP_BATCH_COMPLETION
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
from ncm2.security.grant_binding import AuthorizationBinding
from ncm2.security.issuer import PermitIssuer
from ncm2.tasks import GrantedTaskService, TaskRepository, TaskScheduler, TaskStatus
from ncm2.tasks.models import TaskRecord

BID1 = "a10000000000000000000000000001"  # 已完结 · 空变更
BID2 = "a10000000000000000000000000002"  # 未完结 · 有效变更
TITLE_BID1 = "河上月色"
FINISHED = "已完结"
UNFINISHED = "未完结"


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


@pytest.fixture()
def chain(tmp_path: Path):
    """生产形态全装配：授权服务 → 入口（isolated_test=False）→ writer → 调度器 → 可信任务入口。"""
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
    scheduler = TaskScheduler(repo, entry=entry)
    grant_tasks = GrantedTaskService(repo, grant_service, scheduler=scheduler, isolated_test=True)

    yield {
        "paths": paths, "db": db, "grant_service": grant_service, "entry": entry,
        "repo": repo, "writer": writer, "scheduler": scheduler,
        "grant_tasks": grant_tasks,
    }
    scheduler.stop()
    db.close()


# ---- 取值 / 装配辅助 ----

def _title(db: Database, book_id: str) -> str:
    with db.session() as s:
        return s.get(BookRow, book_id).title


def _completion(db: Database, book_id: str) -> str:
    with db.session() as s:
        return s.get(BookRow, book_id).completion


def _records(writer: LibraryWriter, book_id: str) -> list:
    return writer.list_records(book_id)


def _register(chain: dict, book_id: str, draft: dict) -> tuple[TaskRecord, object]:
    grant_tasks = chain["grant_tasks"]
    params = {"book_id": book_id, "draft": draft}
    return grant_tasks.register_request(
        task_type="meta-edit", name="空变更编辑", params=params,
        action=Action.METADATA_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=[GrantObject(book_id=book_id)], target_drive="local",
        target_path=book_id, mode=Mode.HOME,
    )


def _binding(chain: dict, task: TaskRecord, book_id: str) -> AuthorizationBinding:
    return chain["grant_tasks"].resolve_binding(
        task, object_provider=lambda _t: [GrantObject(book_id=book_id)],
    )


# ======================================================================
# R3-1：生产形态 + binding=None + 空变更 → 拒绝
# ======================================================================

def test_production_missing_binding_empty_change_denied(chain):
    db, writer = chain["db"], chain["writer"]
    draft = {"completion": FINISHED}

    res = writer.apply_edit(BID1, draft, binding=None)

    assert not res.ok
    assert "缺少持久化授权绑定" in (res.reason or "")
    # 资料不变、无操作记录、无写入副作用。
    assert _title(db, BID1) == TITLE_BID1
    assert _completion(db, BID1) == FINISHED
    assert _records(writer, BID1) == []


# ======================================================================
# R3-2：生产形态 + 有效 binding + 空变更 → changed=False，授权仍 ISSUED
# ======================================================================

def test_production_valid_binding_empty_change_ok(chain):
    db, repo, grant_service, writer = (
        chain["db"], chain["repo"], chain["grant_service"], chain["writer"],
    )
    draft = {"completion": FINISHED}
    task, pending = _register(chain, BID1, draft)
    chain["grant_tasks"].confirm_and_enqueue(pending.grant_id)
    binding = _binding(chain, repo.get(task.task_id), BID1)

    res = writer.apply_edit(BID1, draft, binding=binding)

    assert res.ok
    assert res.payload and res.payload.get("changed") is False
    assert _title(db, BID1) == TITLE_BID1
    assert _completion(db, BID1) == FINISHED
    assert _records(writer, BID1) == []

    # 空变更不消费一次性授权：保持 ISSUED，剩余次数仍为 1。
    grant = grant_service.get(pending.grant_id)
    assert grant.status == "issued"
    assert grant.uses_remaining == 1


# ======================================================================
# R3-3：生产形态 + 伪造 binding + 空变更 → 拒绝
# ======================================================================

def test_production_forged_binding_empty_change_denied(chain):
    db, writer = chain["db"], chain["writer"]
    draft = {"completion": FINISHED}
    task, _pending = _register(chain, BID1, draft)

    # 手工拼装一个不存在的伪造句柄绑定（业务层不可自签，此处仅验证核验拒绝）。
    forged = AuthorizationBinding.from_objects(
        grant_id=uuid.uuid4().hex,
        action=Action.METADATA_WRITE, scope=Scope.SINGLE,
        task_id=task.task_id, objects=[GrantObject(book_id=BID1)],
        target_drive="local", target_path=BID1,
    )

    res = writer.apply_edit(BID1, draft, binding=forged)

    assert not res.ok
    assert _title(db, BID1) == TITLE_BID1
    assert _completion(db, BID1) == FINISHED
    assert _records(writer, BID1) == []


# ======================================================================
# R3-4：生产形态 + 已撤销 binding + 空变更 → 拒绝
# ======================================================================

def test_production_revoked_binding_empty_change_denied(chain):
    db, grant_service, writer = chain["db"], chain["grant_service"], chain["writer"]
    draft = {"completion": FINISHED}
    task, pending = _register(chain, BID1, draft)
    issued = grant_service.confirm(pending.grant_id)
    grant_service.revoke(issued.grant_id, "测试撤销")

    record = grant_service.get(issued.grant_id)
    binding = AuthorizationBinding.from_record(
        record, objects=[GrantObject(book_id=BID1)],
        param_digest=GrantService._param_digest({"book_id": BID1, "draft": draft}),
        preview_digest=record.preview_digest,
    )

    res = writer.apply_edit(BID1, draft, binding=binding)

    assert not res.ok
    assert _title(db, BID1) == TITLE_BID1
    assert _completion(db, BID1) == FINISHED
    assert _records(writer, BID1) == []
    assert grant_service.get(issued.grant_id).status == "revoked"


# ======================================================================
# R3-5：生产形态 + 参数摘要漂移 + 空变更 → 拒绝
# ======================================================================

def test_production_param_drift_empty_change_denied(chain):
    db, repo, grant_service, writer = (
        chain["db"], chain["repo"], chain["grant_service"], chain["writer"],
    )
    draft_a = {"completion": FINISHED}
    task, pending = _register(chain, BID1, draft_a)
    chain["grant_tasks"].confirm_and_enqueue(pending.grant_id)

    # 落库后篡改任务参数草稿（模拟执行前参数漂移）；授权摘要仍按 draft_a 固化。
    with db.session() as s:
        row = s.get(TaskRecord, task.task_id)
        stored = json.loads(row.params_json)
        stored["draft"] = {"title": "参数漂移标题"}
        row.params_json = json.dumps(stored, ensure_ascii=False)

    binding = _binding(chain, repo.get(task.task_id), BID1)
    res = writer.apply_edit(BID1, draft_a, binding=binding)

    assert not res.ok
    assert _title(db, BID1) == TITLE_BID1
    assert _completion(db, BID1) == FINISHED
    assert _records(writer, BID1) == []
    assert grant_service.get(pending.grant_id).status != "consumed"


# ======================================================================
# R3-6：生产形态 + 已过期授权 + 空变更 → 拒绝
# ======================================================================

def test_production_expired_binding_empty_change_denied(chain):
    db, grant_service, writer = chain["db"], chain["grant_service"], chain["writer"]
    draft = {"completion": FINISHED}
    _task, pending = _register(chain, BID1, draft)
    issued = grant_service.confirm(pending.grant_id)
    grant_service.expire(issued.grant_id, "测试过期")

    record = grant_service.get(issued.grant_id)
    binding = AuthorizationBinding.from_record(
        record, objects=[GrantObject(book_id=BID1)],
        param_digest=GrantService._param_digest({"book_id": BID1, "draft": draft}),
        preview_digest=record.preview_digest,
    )

    res = writer.apply_edit(BID1, draft, binding=binding)

    assert not res.ok
    assert _title(db, BID1) == TITLE_BID1
    assert _completion(db, BID1) == FINISHED
    assert _records(writer, BID1) == []
    assert grant_service.get(issued.grant_id).status == "expired"


# ======================================================================
# R3-7：显式隔离测试模式既有兼容行为回归不破坏
# ======================================================================

def test_isolated_test_legacy_compat_preserved(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    seed_sample(db)

    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    sec_ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(sec_ctx)
    # 显式隔离测试形态：未装配授权服务，isolated_test=True，保留旧当场凭证链兼容。
    entry = ProtectedOperationEntry(
        guard, hs, issuer, sec_ctx, paths.temp,
        database=db, isolated_test=True,
    )
    writer = LibraryWriter(db, entry)

    draft = {"completion": FINISHED}
    res = writer.apply_edit(BID1, draft, binding=None)

    # 隔离兼容：空变更不拒绝，返回 changed=False。
    assert res.ok
    assert res.payload and res.payload.get("changed") is False
    assert _completion(db, BID1) == FINISHED
    db.close()


# ======================================================================
# R3-8：生产形态批量路径缺绑定 → 整批拒绝（不因空变更分支放行）
# ======================================================================

def test_production_batch_missing_binding_rejected(chain):
    db, writer = chain["db"], chain["writer"]
    draft = {"completion": FINISHED}

    preview = writer.preview_batch([BID2], OP_BATCH_COMPLETION, draft)
    scope = {
        e.book_id: e.expected_updated_at
        for e in preview.entries if e.status == "ok"
    }
    assert set(scope) == {BID2}

    # 生产形态缺持久化绑定：批量整批拒绝，不逐本尝试、不产生写入副作用。
    results = writer.apply_batch(
        [BID2], draft, OP_BATCH_COMPLETION, scope=scope, binding=None,
    )
    assert len(results) == 1
    assert results[0]["ok"] is False
    assert results[0]["changed"] is False
    assert _completion(db, BID2) == UNFINISHED
    assert _records(writer, BID2) == []
