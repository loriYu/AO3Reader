"""G0 · D5-9 verify_grant_only 三类拒绝分支逐条审计证据（隔离环境）。

任务书要求：分别构造真实 ``ProtectedOperationEntry.verify_grant_only()`` 调用，
直查 ``AuditService`` 实际事件存储，覆盖三个拒绝分支：

1. 安全上下文不可用（``SecurityContextUnavailableError``）；
2. 当前运行模式无法识别；
3. ``_authorize_grant()`` 返回拒绝（绑定存在但授权句柄为空 / 伪造绑定）。

每条断言：返回拒绝；出现对应 ``PERMISSION_DENIED``；事件 action / operation /
原因与实际拒绝原因一致；不出现 ``EXEC_SUCCESS``；不消耗 ONCE 授权；不产生业务写入。

口径：真实 ``GrantService`` + 真实 ``ProtectedOperationEntry``（``isolated_test=False``）
+ 真实 ``AuditService`` 入库；``tmp_path`` 隔离库，不写正式库、不接真实云盘。
本文件只补分支直调证据；既有有效空变更 / 撤销 / 过期测试与断言保留不改。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.orm import AuthGrantRow, BookRow
from ncm2.library.seed import seed_sample
from ncm2.security import (
    Action,
    AuditService,
    GrantObject,
    GrantService,
    Mode,
    Scope,
    SecurityContext,
)
from ncm2.security.audit_service import EVENT_EXEC_SUCCESS, EVENT_PERMISSION_DENIED
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.grant_binding import AuthorizationBinding
from ncm2.security.issuer import PermitIssuer
from ncm2.security.mode_registry import ModeRegistry
from ncm2.security.permit import OperationKind

BID1 = "a10000000000000000000000000001"
TITLE_BID1 = "河上月色"
FINISHED = "已完结"
OP = OperationKind.METADATA_WRITE


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _assemble(
    tmp_path: Path,
    *,
    registry: ModeRegistry | None = None,
    context: SecurityContext | None = None,
) -> dict:
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    seed_sample(db)

    grant_service = GrantService(db)
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    sec_ctx = context or SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(sec_ctx)
    audit = AuditService(db)
    entry = ProtectedOperationEntry(
        guard, hs, issuer, sec_ctx, paths.temp,
        database=db, grant_service=grant_service, audit_service=audit,
        mode_registry=registry,
    )
    return {"db": db, "entry": entry, "audit": audit, "grant_service": grant_service}


def _title(db: Database, book_id: str) -> str:
    with db.session() as s:
        return s.get(BookRow, book_id).title


def _grant_count(db: Database) -> int:
    with db.session() as s:
        return s.query(AuthGrantRow).count()


def _denied_events(audit: AuditService) -> list[dict]:
    return audit.list_events(event_type=EVENT_PERMISSION_DENIED)


# ------------------------------------------------- 分支 1：安全上下文不可用


def test_grant_only_context_unavailable_denied_and_audited(tmp_path: Path) -> None:
    """上下文标记不可用：只读核验在上下文读取处 fail-closed，落拒绝审计，
    不占授权、不写业务。"""
    chain = _assemble(
        tmp_path,
        context=SecurityContext(mode="local", authorization="rw", available=False),
    )
    db, entry, audit = chain["db"], chain["entry"], chain["audit"]

    result = entry.verify_grant_only(OP, binding=None)

    assert result is not None
    assert not result.ok
    assert result.operation == OP.value
    assert "安全上下文不可用" in (result.reason or "")

    denied = _denied_events(audit)
    assert len(denied) == 1
    event = denied[0]
    assert event["event_type"] == EVENT_PERMISSION_DENIED
    assert event["action"] == OP.value
    assert event["result"] == "denied"
    assert "安全上下文不可用" in (event["reason"] or "")
    # 不产生伪成功事件。
    assert audit.list_events(event_type=EVENT_EXEC_SUCCESS) == []
    # 不占用 / 签发任何 ONCE 授权；业务行未变。
    assert _grant_count(db) == 0
    assert _title(db, BID1) == TITLE_BID1
    db.close()


# ------------------------------------------------- 分支 2：模式无法识别


def test_grant_only_unrecognized_mode_denied_and_audited(tmp_path: Path) -> None:
    """注册表快照为非 HOME / OFFICE 的不可识别模式：模式核验 fail-closed，
    落拒绝审计，不占授权、不写业务。"""
    # "local" 不属于规范 HOME / OFFICE，快照归一化为空串，闸门判不可识别。
    registry = ModeRegistry("local", "rw", available=True)
    chain = _assemble(tmp_path, registry=registry)
    db, entry, audit = chain["db"], chain["entry"], chain["audit"]

    result = entry.verify_grant_only(OP, binding=None)

    assert result is not None
    assert not result.ok
    assert result.operation == OP.value
    assert "模式无法识别" in (result.reason or "")

    denied = _denied_events(audit)
    assert len(denied) == 1
    event = denied[0]
    assert event["event_type"] == EVENT_PERMISSION_DENIED
    assert event["action"] == OP.value
    assert event["result"] == "denied"
    assert "模式无法识别" in (event["reason"] or "")
    assert audit.list_events(event_type=EVENT_EXEC_SUCCESS) == []
    assert _grant_count(db) == 0
    assert _title(db, BID1) == TITLE_BID1
    db.close()


# ------------------------------------------------- 分支 3：授权句柄为空（伪造绑定）


def test_grant_only_fabricated_binding_empty_grant_id_denied_and_audited(
    tmp_path: Path,
) -> None:
    """绑定存在但授权句柄为空（伪造 / 缺失授权）：``_authorize_grant`` 拒绝，
    落拒绝审计；不占 ONCE、不写业务。"""
    chain = _assemble(tmp_path)
    db, entry, audit = chain["db"], chain["entry"], chain["audit"]

    binding = AuthorizationBinding.from_objects(
        grant_id="",
        action=Action.METADATA_WRITE,
        scope=Scope.SINGLE,
        task_id=None,
        objects=[GrantObject(book_id=BID1)],
    )

    result = entry.verify_grant_only(OP, binding=binding)

    assert result is not None
    assert not result.ok
    assert result.operation == OP.value
    assert "授权记录句柄为空" in (result.reason or "")

    denied = _denied_events(audit)
    assert len(denied) == 1
    event = denied[0]
    assert event["event_type"] == EVENT_PERMISSION_DENIED
    assert event["action"] == OP.value
    assert event["result"] == "denied"
    assert "授权记录句柄为空" in (event["reason"] or "")
    # 绑定主对象标识可追溯落审计（subject 脱敏视图）。
    assert event["subject"] == BID1
    assert audit.list_events(event_type=EVENT_EXEC_SUCCESS) == []
    # 无持久化授权记录，不存在 ONCE 被消耗的可能；业务行未变。
    assert _grant_count(db) == 0
    assert _title(db, BID1) == TITLE_BID1
    db.close()
