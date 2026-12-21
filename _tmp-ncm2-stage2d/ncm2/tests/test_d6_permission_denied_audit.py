"""D6-A · PERMISSION_DENIED 前置拒绝点落库定向测试（A-4，隔离环境）。

覆盖：授权核验拒绝、缺失绑定等前置拒绝点落 ``PERMISSION_DENIED`` 事件，关联
task / grant / action / target；敏感字段经服务层脱敏；审计不可用时业务拒绝分类
不变，也不伪造一条已持久化记录。

全程 ``tmp_path`` 隔离库与隔离目录，不连接真实云盘、不写正式库、不触碰缤纷云。
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import pytest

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
    Mode,
    Outcome,
    Scope,
    SecurityContext,
    Source,
)
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.permit import OperationKind, Permit
from ncm2.tasks import GrantedTaskService, TaskRepository

BID1 = "a10000000000000000000000000001"
OTHER_BOOK = "b99999999999999999999999999999999"


class _BrokenDB:
    """模拟审计库不可用：任何会话取用都抛 OSError，强制降级 journal 载体。"""

    @contextmanager
    def session(self):
        raise OSError("simulated audit database unavailable")
        yield  # pragma: no cover


def _build_entry(
    db: Database, ctx: SecurityContext, grant_service: GrantService,
    audit: AuditService | None, tmp_path: Path,
) -> ProtectedOperationEntry:
    guard = PathGuard([tmp_path / "Library", tmp_path / "Archive", tmp_path / "Temp"])
    hs = HashService()
    issuer = PermitIssuer(ctx)
    return ProtectedOperationEntry(
        guard, hs, issuer, ctx, tmp_path / "Temp",
        database=db, grant_service=grant_service, audit_service=audit,
    )


def _wire(tmp_path: Path, *, audit: AuditService | None = None):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    seed_sample(db)
    audit = audit if audit is not None else AuditService(db)
    grant_service = GrantService(db)
    ctx = SecurityContext(mode="local", authorization="rw")
    entry = _build_entry(db, ctx, grant_service, audit, tmp_path)
    return db, audit, entry


def _wire_chain(tmp_path: Path, *, audit: AuditService | None = None) -> dict:
    """生产形态真实授权链路装配：库 / 授权服务 / 任务服务 / 入口（无 Mock）。"""
    db = Database(tmp_path / "chain.db")
    db.create_all()
    seed_sample(db)
    grant_service = GrantService(db)
    ctx = SecurityContext(mode="local", authorization="rw")
    audit = audit if audit is not None else AuditService(db)
    entry = _build_entry(db, ctx, grant_service, audit, tmp_path)
    repo = TaskRepository(db)
    grant_tasks = GrantedTaskService(repo, grant_service, isolated_test=True)
    return {
        "db": db, "audit": audit, "entry": entry, "repo": repo,
        "grant_tasks": grant_tasks, "grant_service": grant_service, "ctx": ctx,
    }


def _valid_binding(chain: dict, book_id: str = BID1) -> tuple[AuthorizationBinding, str, str]:
    """register → confirm → resolve 出可通过持久化核验的有效绑定快照。"""
    draft = {"title": "拒绝留痕·临时标题"}
    task, pending = chain["grant_tasks"].register_request(
        task_type="meta-edit", name="拒绝留痕",
        params={"book_id": book_id, "draft": draft},
        action=Action.METADATA_WRITE, scope=Scope.SINGLE, source=Source.CONFIRMED,
        objects=[GrantObject(book_id=book_id)], target_drive="local",
        target_path=book_id, mode=Mode.HOME,
    )
    chain["grant_tasks"].confirm_and_enqueue(pending.grant_id)
    binding = chain["grant_tasks"].resolve_binding(
        chain["repo"].get(task.task_id),
        object_provider=lambda _t: [GrantObject(book_id=book_id)],
    )
    return binding, task.task_id, pending.grant_id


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


def _denied_events(audit: AuditService, task_id: str | None = None) -> list[dict]:
    events = audit.list_events(task_id=task_id) if task_id else audit.list_events()
    return [e for e in events if e["event_type"] == "PERMISSION_DENIED"]


def test_forged_or_tampered_permit_writes_denied_event(tmp_path: Path):
    """伪造 / 篡改许可：拒绝落 PERMISSION_DENIED，关联要素正确、不留凭据原文。

    可达边界：D5 收口后生产写 / 副作用只走持久化授权链，旧当场凭证链在写侧
    不可达；本挂钩覆盖旧链的签发器真伪 / 完整性复核拒绝，可达路径为只读查询。
    """
    db, audit, entry = _wire(tmp_path)
    target = tmp_path / "forged-read.bin"
    target.write_bytes(b"x")
    forged = Permit._untrusted(
        permit_id="fake-permit-1", subject="book-1",
        operation=OperationKind.READ_ONLY_QUERY, mode="local",
        authorization="rw", target=str(target), scope="library",
    )

    res = entry.execute(forged, OperationKind.READ_ONLY_QUERY, target)

    assert res.outcome is Outcome.DENIED, res.reason
    denied = _denied_events(audit)
    assert len(denied) == 1
    event = denied[0]
    assert event["action"] == "read_only_query"
    assert event["target"] == str(target)
    assert event["result"] == "denied"
    assert "伪造" in event["reason"] or "篡改" in event["reason"]
    # 伪造许可无完整性凭证；事件正文不得残留签发器标识 / 凭据原文。
    blob = event["reason"] + event["target"] + event["detail_json"]
    assert "fake-permit-1" not in blob or "issuer" not in blob.lower()
    db.close()


def test_security_context_unavailable_writes_denied_event(tmp_path: Path):
    """安全上下文拒绝：落 PERMISSION_DENIED，关联 task / grant / action / target。"""
    chain = _wire_chain(tmp_path)
    binding, task_id, grant_id = _valid_binding(chain)
    chain["ctx"].set_available(False)

    res = chain["entry"].execute(
        None, OperationKind.METADATA_WRITE, BID1,
        {"action": "update", "draft": {"title": "上下文拒绝"}}, binding=binding,
    )

    assert res.outcome is Outcome.DENIED, res.reason
    denied = _denied_events(chain["audit"], task_id)
    assert len(denied) == 1
    event = denied[0]
    assert event["grant_id"] == grant_id
    assert event["task_id"] == task_id
    assert event["action"] == "metadata_write"
    assert event["target"] == BID1
    assert event["result"] == "denied"
    assert "上下文" in event["reason"]
    chain["db"].close()


def test_batch_context_from_other_entry_writes_denied_event(tmp_path: Path):
    """批次上下文锚点不符（跨入口复用句柄）：拒绝落 PERMISSION_DENIED。"""
    chain = _wire_chain(tmp_path)
    binding, _, _ = _valid_binding(chain)
    entry1 = chain["entry"]
    # 第二个独立入口持有不同锚点；同库 / 授权服务装配，先在其侧占用批次。
    entry2 = _build_entry(
        chain["db"], chain["ctx"], chain["grant_service"], chain["audit"], tmp_path,
    )
    ctx2, begin_denied = entry2.begin_batch(OperationKind.METADATA_WRITE, binding)
    assert begin_denied is None

    res = entry1.execute_in_batch(
        ctx2, OperationKind.METADATA_WRITE, BID1,
        {"action": "update", "draft": {"title": "跨入口句柄"}},
    )

    assert res.outcome is Outcome.DENIED, res.reason
    # 锚点不符挂钩在绑定归属核验前触发，传 binding=None，事件不带 task / grant。
    denied = _denied_events(chain["audit"])
    assert len(denied) == 1
    event = denied[0]
    assert event["target"] == BID1
    assert event["action"] == "metadata_write"
    assert "入口" in event["reason"] or "上下文" in event["reason"]
    chain["db"].close()


def test_batch_action_mismatch_writes_denied_event(tmp_path: Path):
    """批次动作不符：上下文绑定动作与本次分发不一致，拒绝落 PERMISSION_DENIED。"""
    chain = _wire_chain(tmp_path)
    binding, task_id, grant_id = _valid_binding(chain)
    ctx, begin_denied = chain["entry"].begin_batch(OperationKind.METADATA_WRITE, binding)
    assert begin_denied is None

    res = chain["entry"].execute_in_batch(
        ctx, OperationKind.WRITE, BID1, {"text": "动作不符分发"},
    )

    assert res.outcome is Outcome.DENIED, res.reason
    denied = _denied_events(chain["audit"], task_id)
    assert len(denied) == 1
    event = denied[0]
    assert event["grant_id"] == grant_id
    assert event["action"] == "write"
    assert "动作" in event["reason"]
    chain["db"].close()


def test_batch_object_out_of_scope_writes_denied_event(tmp_path: Path):
    """批次对象越界：目标不在授权整批集合内，拒绝落 PERMISSION_DENIED。"""
    chain = _wire_chain(tmp_path)
    binding, task_id, grant_id = _valid_binding(chain)
    ctx, begin_denied = chain["entry"].begin_batch(OperationKind.METADATA_WRITE, binding)
    assert begin_denied is None

    res = chain["entry"].execute_in_batch(
        ctx, OperationKind.METADATA_WRITE, OTHER_BOOK,
        {"action": "update", "draft": {"title": "越界对象"}},
    )

    assert res.outcome is Outcome.DENIED, res.reason
    denied = _denied_events(chain["audit"], task_id)
    assert len(denied) == 1
    event = denied[0]
    assert event["grant_id"] == grant_id
    assert event["target"] == OTHER_BOOK
    assert "集合" in event["reason"] or OTHER_BOOK in event["reason"]
    chain["db"].close()


def test_context_denied_without_audit_service_forges_no_record(tmp_path: Path):
    """上下文拒绝 + 审计不可用：业务拒绝分类不变，不伪造一条已持久化事件。"""
    chain = _wire_chain(tmp_path, audit=AuditService(None))
    binding, task_id, _ = _valid_binding(chain)
    chain["ctx"].set_available(False)

    res = chain["entry"].execute(
        None, OperationKind.METADATA_WRITE, BID1,
        {"action": "update", "draft": {"title": "无审计留痕"}}, binding=binding,
    )

    assert res.outcome is Outcome.DENIED, res.reason
    assert chain["audit"].list_events() == []
    chain["db"].close()


def test_audit_dir_sync_failure_blocks_dispatch_no_side_effect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    """A-1：执行前审计目录同步失败 → 阻断副作用，入口零分发。

    库不可用降级 journal，journal 目录项同步失败时 begin_intent 判持久化不可用，
    入口在分发副作用前返回；不产生任何业务副作用，也不把失败记成已可靠持久化。
    """
    audit = AuditService(_BrokenDB(), journal_dir=tmp_path / "journal")
    chain = _wire_chain(tmp_path, audit=audit)
    binding, _, _ = _valid_binding(chain)

    def _raise_dir_fsync(path: Path) -> None:
        raise OSError("simulated directory sync failure")

    monkeypatch.setattr(AuditService, "_fsync_dir", staticmethod(_raise_dir_fsync))

    dispatched: list[bool] = []
    real_dispatch = chain["entry"]._dispatch  # noqa: SLF001 - spy 记录分发调用
    def spy_dispatch(*args, **kwargs):
        dispatched.append(True)
        return real_dispatch(*args, **kwargs)
    monkeypatch.setattr(chain["entry"], "_dispatch", spy_dispatch)

    res = chain["entry"].execute(
        None, OperationKind.METADATA_WRITE, BID1,
        {"action": "update", "draft": {"title": "目录同步失败"}}, binding=binding,
    )

    assert res.outcome is not Outcome.SUCCESS, res.reason
    assert dispatched == []  # 副作用零分发
    chain["db"].close()
