"""批次 D-β：上下文撤销 / 变更事件订阅通道定向测试（隔离环境，单进程）。

口径：
- 被测总线为进程内内存事件通道；不跨进程、不构成生产权威事件系统（UV-7 挂账）。
- 事件仅为通知，不代替执行前权威上下文快照读取与许可复核。
- 全部使用 tmp_path 隔离库，不连正式库 / 正式资料目录 / 真实云端。
"""

from __future__ import annotations

from dataclasses import fields
from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.security import (
    Action,
    AUTHORIZATION_CHANGED,
    ContextEvent,
    ContextEventBus,
    GRANT_REVOKED,
    GrantObject,
    GrantService,
    MODE_CHANGED,
    Mode,
    Scope,
    Source,
)
from ncm2.security.context_events import EVENT_PAYLOAD_FIELDS
from ncm2.security.errors import GrantModeMismatchError
from ncm2.security.mode_registry import ModeRegistry


# ---------------------------------------------------------------------------
# 夹具与辅助
# ---------------------------------------------------------------------------


def _make_event(kind: str, version: int = 1, subject: str = "mode") -> ContextEvent:
    return ContextEvent(kind=kind, version=version, subject=subject)


def _db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    return db


def _issue(svc: GrantService) -> object:
    objs = [GrantObject(book_id="b1", object_hash="h1", size=10, version_snapshot="v1")]
    req = svc.submit_request(
        mode=Mode.HOME, action=Action.CLOUD_UPLOAD, scope=Scope.SELECTED,
        source=Source.EXCEPTION, objects=objs, task_id="task-1",
        target_drive="cloud", target_path="/upload", params={"k": 1},
    )
    pending = svc.finalize_preview(req.grant_id, objects=objs, params={"k": 1},
                                   snapshot_json='{"version":1}')
    return svc.confirm(pending.grant_id)


# ---------------------------------------------------------------------------
# 总线基础语义
# ---------------------------------------------------------------------------


def test_subscribe_receives_event():
    """正常订阅后能收到匹配事件。"""
    bus = ContextEventBus()
    received: list[ContextEvent] = []
    bus.subscribe(received.append)

    bus.publish(_make_event(MODE_CHANGED, version=1))
    assert len(received) == 1
    assert received[0].kind == MODE_CHANGED
    assert received[0].version == 1


def test_unsubscribe_no_longer_receives():
    """取消订阅后不再收到事件。"""
    bus = ContextEventBus()
    received: list[ContextEvent] = []
    sub = bus.subscribe(received.append)

    bus.publish(_make_event(MODE_CHANGED))
    sub.unsubscribe()
    bus.publish(_make_event(MODE_CHANGED))

    assert len(received) == 1
    assert bus.subscriber_count() == 0


def test_multiple_subscribers_independent():
    """多订阅者各自独立收到同一条事件。"""
    bus = ContextEventBus()
    first: list[ContextEvent] = []
    second: list[ContextEvent] = []
    bus.subscribe(first.append)
    bus.subscribe(second.append)

    bus.publish(_make_event(AUTHORIZATION_CHANGED))

    assert len(first) == 1
    assert len(second) == 1


def test_one_handler_failure_isolated_from_others():
    """单个订阅者处理抛异常不阻断其他订阅者接收。"""
    bus = ContextEventBus()
    good: list[ContextEvent] = []

    def bad(_event: ContextEvent) -> None:
        raise RuntimeError("订阅者内部故障")

    bus.subscribe(bad)
    bus.subscribe(good.append)

    bus.publish(_make_event(GRANT_REVOKED, subject="g1"))

    assert len(good) == 1
    assert bus.recent_handler_errors() and \
        bus.recent_handler_errors()[0]["error_type"] == "RuntimeError"


def test_publish_with_no_subscribers_safe():
    """无订阅者时发布事件安全返回，不抛错。"""
    bus = ContextEventBus()
    bus.publish(_make_event(MODE_CHANGED))
    bus.publish(_make_event(GRANT_REVOKED, subject="g-x"))
    assert bus.subscriber_count() == 0


def test_kind_filter_only_delivers_matching_types():
    """按事件类型过滤：不匹配类型不分发。"""
    bus = ContextEventBus()
    only_revoked: list[ContextEvent] = []
    bus.subscribe(only_revoked.append, kinds=[GRANT_REVOKED])

    bus.publish(_make_event(MODE_CHANGED))
    bus.publish(_make_event(AUTHORIZATION_CHANGED))
    bus.publish(_make_event(GRANT_REVOKED, subject="g9"))

    assert len(only_revoked) == 1
    assert only_revoked[0].subject == "g9"


def test_subscription_context_manager_closes():
    """上下文管理退出后等价于取消订阅。"""
    bus = ContextEventBus()
    received: list[ContextEvent] = []
    with bus.subscribe(received.append) as sub:
        assert sub.active
        bus.publish(_make_event(MODE_CHANGED))
    assert not sub.active
    bus.publish(_make_event(MODE_CHANGED))
    assert len(received) == 1


# ---------------------------------------------------------------------------
# 版本代际与陈旧事件
# ---------------------------------------------------------------------------


def test_stale_version_does_not_overwrite_newer_state():
    """订阅者按版本代际保留最新状态；旧版本事件不得覆盖新版本。"""
    bus = ContextEventBus()
    state: dict[str, int] = {}

    def handler(event: ContextEvent) -> None:
        if "version" not in state or event.version > state["version"]:
            state["version"] = event.version

    bus.subscribe(handler)
    bus.publish(_make_event(MODE_CHANGED, version=2))
    bus.publish(_make_event(MODE_CHANGED, version=1))  # 陈旧事件
    bus.publish(_make_event(MODE_CHANGED, version=3))

    assert state["version"] == 3


# ---------------------------------------------------------------------------
# 注册表事件接线：模式变化 / 授权范围变化
# ---------------------------------------------------------------------------


def test_registry_emits_mode_and_authorization_events_on_full_switch():
    """模式与授权同时切换：分别发出 MODE_CHANGED 与 AUTHORIZATION_CHANGED。"""
    bus = ContextEventBus()
    registry = ModeRegistry("home", "ro", bus=bus)
    events: list[ContextEvent] = []
    bus.subscribe(events.append)

    result = registry.switch_to("office", "rw")

    kinds = [e.kind for e in events]
    assert MODE_CHANGED in kinds
    assert AUTHORIZATION_CHANGED in kinds
    # 事件版本与切换后权威版本一致。
    assert events[0].version == result.version
    assert result.after.mode == "office"
    assert result.after.authorization == "rw"


def test_registry_authorization_only_switch_emits_scope_event():
    """模式不变、仅授权等级变化：只发 AUTHORIZATION_CHANGED，不发模式事件。"""
    bus = ContextEventBus()
    registry = ModeRegistry("office", "ro", bus=bus)
    events: list[ContextEvent] = []
    bus.subscribe(events.append)

    registry.switch_to("office", "rw")

    kinds = [e.kind for e in events]
    assert kinds == [AUTHORIZATION_CHANGED]
    assert events[0].authorization == "rw"


def test_registry_without_bus_keeps_legacy_no_event_behavior():
    """未注入总线时保持既有行为，不构造事件通道。"""
    registry = ModeRegistry("home", "ro")
    registry.switch_to("office", "rw")
    assert registry.snapshot().mode == "office"


# ---------------------------------------------------------------------------
# 授权撤销事件接线
# ---------------------------------------------------------------------------


def test_grant_revoked_event_carries_grant_id(tmp_path: Path):
    """撤销终态后发布 GRANT_REVOKED，载荷只带 grant_id。"""
    bus = ContextEventBus()
    svc = GrantService(_db(tmp_path), bus=bus)
    issued = _issue(svc)
    events: list[ContextEvent] = []
    bus.subscribe(events.append)

    svc.revoke(issued.grant_id, "用户撤销")

    assert len(events) == 1
    event = events[0]
    assert event.kind == GRANT_REVOKED
    assert event.grant_id == issued.grant_id
    assert event.subject == issued.grant_id


def test_handler_failure_does_not_restore_old_grant(tmp_path: Path):
    """撤销事件回调故障不影响授权终态；旧授权不会被恢复为有效。"""
    bus = ContextEventBus()
    svc = GrantService(_db(tmp_path), bus=bus)
    issued = _issue(svc)

    def bad(_event: ContextEvent) -> None:
        raise RuntimeError("撤销通知回调故障")

    bus.subscribe(bad)
    svc.revoke(issued.grant_id, "用户撤销")

    # 撤销为终态：回调异常不回滚授权；再次撤销应被状态机拒绝，反证当前已是终态。
    with pytest.raises(Exception):
        svc.revoke(issued.grant_id, "二次撤销")


# ---------------------------------------------------------------------------
# 隐私载荷白名单
# ---------------------------------------------------------------------------


def test_event_payload_whitelist_excludes_sensitive_fields():
    """事件字段集合严格等于隐私白名单；不含凭证 / 摘要 / 路径 / 任务等敏感字段。"""
    field_names = {f.name for f in fields(ContextEvent)}
    assert field_names == EVENT_PAYLOAD_FIELDS

    forbidden = {"token", "secret", "hmac", "object_hash", "preview_digest",
                 "param_digest", "target_path", "target_drive", "task_id",
                 "issuer_ref", "objects"}
    assert not (field_names & forbidden)


def test_event_carries_no_secret_or_digest():
    """构造撤销事件后，事件属性中不出现凭证 / 摘要 / 路径取值。"""
    bus = ContextEventBus()
    captured: list[ContextEvent] = []
    bus.subscribe(captured.append)
    bus.publish(ContextEvent(
        kind=GRANT_REVOKED, version=0, subject="g1", grant_id="g1",
    ))
    event = captured[0]
    attrs = vars(event)
    assert "preview_digest" not in attrs
    assert "param_digest" not in attrs
    assert "target_path" not in attrs
    assert "secret" not in attrs


# ---------------------------------------------------------------------------
# 事件不替代执行前权威复核
# ---------------------------------------------------------------------------


def test_execution_path_still_rechecks_authoritative_mode(tmp_path: Path):
    """通知之后，执行路径仍按权威上下文核验；陈旧缓存不被用于放行。"""
    bus = ContextEventBus()
    svc = GrantService(_db(tmp_path), bus=bus)
    issued = _issue(svc)  # 签发于 HOME

    registry = ModeRegistry("home", "ro", bus=bus)
    # 订阅者收到通知后应重新读取权威快照；这里模拟其读取注册表当前模式。
    cached: dict[str, str] = {}
    bus.subscribe(lambda e: cached.update(mode=registry.snapshot().mode))

    registry.switch_to("office", "rw")  # 权威上下文已切到 office
    assert cached["mode"] == "office"  # 通知后重读权威值，而非沿用 home

    # 执行前核验：以当前权威模式 office 复核 HOME 签发的授权 → 必须拒绝。
    kwargs = dict(
        task_id=issued.task_id, objects=list(issued.objects),
        action=Action.CLOUD_UPLOAD, scope=Scope.SELECTED,
        target_drive="cloud", target_path="/upload",
        param_digest=issued.param_digest, preview_digest=issued.preview_digest,
    )
    with pytest.raises(GrantModeMismatchError):
        svc.verify(issued.grant_id, expected_mode="office", **kwargs)
