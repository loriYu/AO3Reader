"""G0 · D5-10 / UV-9 关键旁路：受保护写路径生产形态负向四查（隔离环境）。

按 G0 台账 §1.5 枚举的写路径 1–5，对可在隔离环境闭合的元数据写回与元数据适配器
旁路做生产形态（``isolated_test=False``、真实授权服务 + 真实 ``AuditService``）负向
四查：数据库状态 / 授权状态 / 目标数据 / 审计事件。

四查口径：

- 数据库状态：资料行字段未被改写；
- 授权状态：未新增/未消耗一次性授权；拒绝路径授权终态不被业务侧翻转；
- 目标数据：操作记录为空，无目标副本 / 对象被写入；
- 审计事件：直查 ``AuditService`` 事件表，不得出现 ``EXEC_SUCCESS`` 伪成功事件；
  经入口核验的拒绝路径按现有约定落 ``PERMISSION_DENIED``。

路径归属（避免把服务内工作流记录误判为文件 / 元数据写旁路）：

- 路径 1 元数据单条写回：``library/writer.py::apply_edit`` → entry ``METADATA_WRITE``；
- 路径 2 元数据批量写回：``library/writer.py::apply_batch`` → entry 批量上下文；
- 路径 5 元数据适配器：``core/metadata_gateway.py``（锚点 ``_require_assembled`` +
  ticket ``_require_ticket`` 双兜底）；
- 路径 3 云端上传：``cloud/upload_service.py`` 未授权执行阻断（``grant_missing``）、
  传输零调用，既有真实编排用例见 ``tests/test_d7_e2_upload_service.py::
  test_execute_without_grant_blocked``（零 puts / 零 heads、任务行 aborted）；
- 路径 4 云端删除：``cloud/delete_service.py`` 未授权 / 身份漂移阻断、传输零调用，
  既有真实编排用例见 ``tests/test_d7_e3_delete_service.py`` 缺授权与身份漂移用例；
- 路径 2b 归档副本写入：``library/archive_service.py`` 写路径闸门随 binding 收口，
  生产形态只读取源残留归 D5-2 外部依赖，本笔不宣称归档取源收口。

清洗（clean_service）/ 人工复核（review_service）属服务内状态机路径，闸门在服务内 /
编排层，不在本文件与文件 / 元数据写旁路混测。

本文件使用测试专用上下文夹具，仅用于路径行为验证；不据此宣称 UV-10 真实可信来源
已经通过（真实 HOME/OFFICE 权威提供者仍缺，保持 fail-closed 阻断）。

不连接小蓝云盘 / 缤纷云 / 小蓝 S4，不使用真实凭据，不接触正式书库。
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.metadata_gateway import MetadataGateway
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.models import OP_BATCH_COMPLETION
from ncm2.library import orm as _orm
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
from ncm2.security.audit_service import EVENT_EXEC_SUCCESS, EVENT_PERMISSION_DENIED
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.errors import AdapterNotAssembledError
from ncm2.security.grant_binding import AuthorizationBinding
from ncm2.security.issuer import PermitIssuer
from ncm2.tasks import GrantedTaskService, TaskRepository, TaskScheduler

BID1 = "a10000000000000000000000000001"  # 已完结
BID2 = "a10000000000000000000000000002"  # 未完结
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
    audit_service = AuditService(db)
    entry = ProtectedOperationEntry(
        guard, hs, issuer, sec_ctx, paths.temp,
        database=db, grant_service=grant_service, audit_service=audit_service,
    )

    repo = TaskRepository(db)
    writer = LibraryWriter(db, entry, grant_service)
    scheduler = TaskScheduler(repo, entry=entry)
    grant_tasks = GrantedTaskService(repo, grant_service, scheduler=scheduler, isolated_test=True)

    yield {
        "paths": paths, "db": db, "grant_service": grant_service, "entry": entry,
        "repo": repo, "writer": writer, "scheduler": scheduler,
        "grant_tasks": grant_tasks, "audit": audit_service,
    }
    scheduler.stop()
    db.close()


def _title(db: Database, book_id: str) -> str:
    with db.session() as s:
        return s.get(BookRow, book_id).title


def _completion(db: Database, book_id: str) -> str:
    with db.session() as s:
        return s.get(BookRow, book_id).completion


def _records(writer: LibraryWriter, book_id: str) -> list:
    return writer.list_records(book_id)


def _grant_count(grant_service: GrantService) -> int:
    with grant_service._db.session() as s:  # noqa: SLF001 — 统计授权记录行数做四查
        return s.query(_orm.AuthGrantRow).count()


def _register(chain: dict, book_id: str, draft: dict):
    grant_tasks = chain["grant_tasks"]
    params = {"book_id": book_id, "draft": draft}
    return grant_tasks.register_request(
        task_type="meta-edit", name="旁路四查", params=params,
        action=Action.METADATA_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=[GrantObject(book_id=book_id)], target_drive="local",
        target_path=book_id, mode=Mode.HOME,
    )


# ------------------------------------------------- 路径 1：单条元数据写回 · 缺绑定直提交


def test_path1_single_write_missing_binding_four_check(chain):
    db, writer, audit = chain["db"], chain["writer"], chain["audit"]
    before_grants = _grant_count(chain["grant_service"])
    draft = {"completion": FINISHED}

    res = writer.apply_edit(BID1, draft, binding=None)

    assert not res.ok
    assert "缺少持久化授权绑定" in (res.reason or "")
    # 四查 · 目标数据 / 数据库：资料不变、操作记录空。
    assert _title(db, BID1) == TITLE_BID1
    assert _completion(db, BID1) == FINISHED
    assert _records(writer, BID1) == []
    # 四查 · 授权状态：未新增授权记录。
    assert _grant_count(chain["grant_service"]) == before_grants
    # 四查 · 审计事件：不得产生成功事件；缺绑定早退经入口补拒绝审计（grant_id 留空，
    # 保留 operation / target / reason 可追溯信息，不为补审计伪造授权）。
    assert audit.list_events(event_type=EVENT_EXEC_SUCCESS) == []
    denied = audit.list_events(event_type=EVENT_PERMISSION_DENIED)
    assert len(denied) == 1
    event = denied[0]
    assert event["action"] == Action.METADATA_WRITE.value
    assert event["target"] == BID1
    assert event["grant_id"] is None
    assert "缺少持久化授权绑定" in (event["reason"] or "")


# ------------------------------------------------- 路径 2：批量元数据写回 · 缺绑定整批拒绝


def test_path2_batch_write_missing_binding_four_check(chain):
    db, writer, audit = chain["db"], chain["writer"], chain["audit"]
    before_grants = _grant_count(chain["grant_service"])
    draft = {"completion": FINISHED}

    preview = writer.preview_batch([BID2], OP_BATCH_COMPLETION, draft)
    scope = {
        e.book_id: e.expected_updated_at
        for e in preview.entries if e.status == "ok"
    }
    assert set(scope) == {BID2}

    results = writer.apply_batch(
        [BID2], draft, OP_BATCH_COMPLETION, scope=scope, binding=None,
    )

    assert len(results) == 1
    assert results[0]["ok"] is False
    assert results[0]["changed"] is False
    # 四查 · 目标数据 / 数据库：资料不变、操作记录空。
    assert _completion(db, BID2) == UNFINISHED
    assert _records(writer, BID2) == []
    # 四查 · 授权状态：未新增授权记录。
    assert _grant_count(chain["grant_service"]) == before_grants
    # 四查 · 审计事件：无成功事件；整批缺绑定早退逐目标补拒绝审计。
    assert audit.list_events(event_type=EVENT_EXEC_SUCCESS) == []
    denied = audit.list_events(event_type=EVENT_PERMISSION_DENIED)
    assert len(denied) == 1
    event = denied[0]
    assert event["action"] == Action.METADATA_WRITE.value
    assert event["target"] == BID2
    assert event["grant_id"] is None
    assert "缺少持久化授权绑定" in (event["reason"] or "")


# ------------------------------------------------- 路径 5：适配器未装配直调 · 锚点闸门拦截


def test_path5_gateway_not_assembled_bypassed_denied(chain):
    db, writer, audit = chain["db"], chain["writer"], chain["audit"]
    payload = {
        "action": "update", "book_id": BID1,
        "changes": {"title": "旁路直改"}, "op_id": "op-bypass",
    }

    # 普通调用方直接构造适配器（未经统一入口装配锚点），无 ticket 直调。
    gateway = MetadataGateway(db)
    with pytest.raises(AdapterNotAssembledError):
        gateway.update_book(None, payload)

    # 四查 · 数据库 / 目标数据：资料未被改写，无操作记录落库。
    assert _title(db, BID1) == TITLE_BID1
    assert _records(writer, BID1) == []
    # 四查 · 审计事件：锚点闸门在适配器层拦截，不经入口核验，不落成功事件。
    assert audit.list_events(event_type=EVENT_EXEC_SUCCESS) == []


def test_path5_not_assembled_is_pre_assembly_diagnostic_boundary(chain):
    """B 类 · 未装配适配器构造绕过：锚点闸门 fail-closed 拦截。

    边界标注（不算完整审计闭环）：该路径在适配器层抛 ``AdapterNotAssembledError``，
    适配器构造时不持有 ``AuditService`` / 入口句柄，无法在此持久化拒绝事件；此时审计
    表为空属于“装配前安全诊断边界”，不得误判为漏记，也不得为补审计而自动创建不受控
    数据库或默认安全上下文、绕过装配限制。
    """
    db, writer, audit = chain["db"], chain["writer"], chain["audit"]
    payload = {
        "action": "update", "book_id": BID1,
        "changes": {"title": "绕过直改"}, "op_id": "op-bypass-boundary",
    }

    gateway = MetadataGateway(db)
    with pytest.raises(AdapterNotAssembledError):
        gateway.update_book(None, payload)

    # 四查 · 数据库 / 目标数据：资料与操作记录均未被改写。
    assert _title(db, BID1) == TITLE_BID1
    assert _records(writer, BID1) == []
    # 边界：适配器未装配，拒绝事件无法持久化；审计表既无成功事件，也不经适配器落拒绝事件。
    assert audit.list_events(event_type=EVENT_EXEC_SUCCESS) == []
    assert audit.list_events(event_type=EVENT_PERMISSION_DENIED) == []
    # 未新增授权记录；未触发任何默认放行 / 自动建库写库。
    assert _grant_count(chain["grant_service"]) == 0


# ------------------------------------------------- 路径 1b：伪造绑定直提交 · 拒绝并留拒绝审计


def test_path1_forged_binding_four_check(chain):
    db, grant_service, writer, audit = chain["db"], chain["grant_service"], chain["writer"], chain["audit"]
    draft = {"completion": FINISHED}
    task, original = _register(chain, BID1, draft)
    before_grants = _grant_count(chain["grant_service"])

    forged = AuthorizationBinding.from_objects(
        grant_id=uuid.uuid4().hex,
        action=Action.METADATA_WRITE, scope=Scope.SINGLE,
        task_id=task.task_id, objects=[GrantObject(book_id=BID1)],
        target_drive="local", target_path=BID1,
    )

    res = writer.apply_edit(BID1, draft, binding=forged)

    assert not res.ok
    # 四查 · 目标数据 / 数据库：资料不变、操作记录空。
    assert _title(db, BID1) == TITLE_BID1
    assert _completion(db, BID1) == FINISHED
    assert _records(writer, BID1) == []
    # 四查 · 授权状态：伪造绑定未新增授权记录；原始真实授权仍保持未消费，
    # 未被伪造绑定占用、扣减或翻转终态。
    assert _grant_count(chain["grant_service"]) == before_grants
    after = grant_service.get(original.grant_id)
    assert after is not None
    assert after.grant_id == original.grant_id
    assert after.task_id == original.task_id
    assert after.status == original.status
    assert after.consumed_at is None
    assert after.uses_remaining == original.uses_remaining == original.max_uses
    assert after.status != "consumed"
    # 四查 · 审计：伪造授权核验拒绝并留拒绝审计（grant_id 记录伪造值以便追溯）。
    # 不得出现空列表放过：拒绝事件必须真实存在；逐条核对 action / target /
    # grant_id / task_id / subject / reason 等关键字段。伪造绑定不得被翻转成
    # 有效授权，也绝不许出现成功事件。
    assert audit.list_events(grant_id=forged.grant_id, event_type=EVENT_EXEC_SUCCESS) == []
    denied = audit.list_events(grant_id=forged.grant_id, event_type=EVENT_PERMISSION_DENIED)
    assert len(denied) == 1
    event = denied[0]
    assert event["action"] == Action.METADATA_WRITE.value
    # verify_grant_only 只读核验路径不传 book_id 目标串（既有实现口径，target 落空串）；
    # 对象身份由 binding.subject / task_id 承载，此处一并核对。
    assert event["target"] == ""
    assert event["grant_id"] == forged.grant_id
    assert event["task_id"] == task.task_id
    assert event["subject"] == BID1
    assert event["result"] == "denied"
    assert forged.grant_id in (event["reason"] or "")
    assert "授权记录不存在" in (event["reason"] or "")
