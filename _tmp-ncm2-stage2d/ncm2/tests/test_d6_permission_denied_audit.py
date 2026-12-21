"""D6-A · PERMISSION_DENIED 前置拒绝点落库定向测试（A-4，隔离环境）。

覆盖：授权核验拒绝、缺失绑定等前置拒绝点落 ``PERMISSION_DENIED`` 事件，关联
task / grant / action / target；敏感字段经服务层脱敏；审计不可用时业务拒绝分类
不变，也不伪造一条已持久化记录。

全程 ``tmp_path`` 隔离库与隔离目录，不连接真实云盘、不写正式库、不触碰缤纷云。
"""

from __future__ import annotations

from pathlib import Path

from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.seed import seed_sample
from ncm2.security import (
    Action,
    AuditService,
    AuthorizationBinding,
    GrantObject,
    GrantService,
    Outcome,
    Scope,
    SecurityContext,
)
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.permit import OperationKind

BID1 = "a10000000000000000000000000001"


def _wire(tmp_path: Path, *, audit: AuditService | None = None):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    seed_sample(db)
    audit = audit if audit is not None else AuditService(db)
    grant_service = GrantService(db)
    guard = PathGuard([tmp_path / "Library", tmp_path / "Archive", tmp_path / "Temp"])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    entry = ProtectedOperationEntry(
        guard, hs, issuer, ctx, tmp_path / "Temp",
        database=db, grant_service=grant_service, audit_service=audit,
    )
    return db, audit, entry


def _bad_binding() -> AuthorizationBinding:
    """指向不存在授权记录的绑定快照：核验应抛 GrantNotFoundError 被拒。"""
    return AuthorizationBinding.from_objects(
        grant_id="grant-not-found",
        action=Action.METADATA_WRITE,
        scope=Scope.SINGLE,
        task_id="t-deny",
        objects=[GrantObject(book_id=BID1)],
        target_drive="local",
        target_path=BID1,
    )


def test_grant_denial_writes_permission_denied_event(tmp_path: Path):
    """授权核验拒绝：落 PERMISSION_DENIED，关联 task / grant / action / target。"""
    db, audit, entry = _wire(tmp_path)
    binding = _bad_binding()

    res = entry.execute(
        None, OperationKind.METADATA_WRITE, BID1,
        {"action": "update", "draft": {"title": "拒绝留痕"}},
        binding=binding,
    )

    assert res.outcome is Outcome.DENIED, res.reason
    denied = [
        e for e in audit.list_events(task_id="t-deny")
        if e["event_type"] == "PERMISSION_DENIED"
    ]
    assert len(denied) == 1
    event = denied[0]
    assert event["grant_id"] == "grant-not-found"
    assert event["task_id"] == "t-deny"
    assert event["action"] == "metadata_write"
    assert event["target"] == BID1
    assert event["result"] == "denied"
    db.close()


def test_missing_binding_denied_with_audit_event(tmp_path: Path):
    """缺失绑定：前置拒绝落 PERMISSION_DENIED，业务结果仍为 DENIED。"""
    db, audit, entry = _wire(tmp_path)

    res = entry.execute(
        None, OperationKind.METADATA_WRITE, BID1,
        {"action": "update", "draft": {"title": "缺绑定"}},
        binding=None,
    )

    assert res.outcome is Outcome.DENIED, res.reason
    denied = [e for e in audit.list_events() if e["event_type"] == "PERMISSION_DENIED"]
    assert len(denied) == 1
    assert "绑定" in denied[0]["reason"]
    db.close()


def test_audit_unavailable_keeps_denied_classification_without_forged_record(tmp_path: Path):
    """审计无可靠库：拒绝结果分类不变（DENIED），不抛异常、不落伪造事件。"""
    db, audit, entry = _wire(tmp_path, audit=AuditService(None))
    binding = _bad_binding()

    res = entry.execute(
        None, OperationKind.METADATA_WRITE, BID1,
        {"action": "update", "draft": {"title": "审计不可用"}},
        binding=binding,
    )

    assert res.outcome is Outcome.DENIED, res.reason
    # 审计不可用：无事件落库，业务拒绝分类未被改写。
    assert audit.list_events() == []
    db.close()
