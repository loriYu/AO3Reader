"""批次 D-γ：模式切换与授权交互界面定向测试（offscreen，隔离环境）。

口径：
- 页面只消费 ModeRegistry 快照 / GrantService 列表 / ModeSwitchService 既有入口；
  不在 UI 层判定准入、不签发 / 占用 / 撤销授权。
- 事件仅触发重读权威状态；不连正式库、正式资料目录或真实云端。
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from ncm2.db.database import Database  # noqa: E402
from ncm2.security import (  # noqa: E402
    Action,
    GrantObject,
    GrantService,
    Mode,
    Scope,
    Source,
)
from ncm2.security.context_events import ContextEventBus  # noqa: E402
from ncm2.security.mode_registry import ModeRegistry  # noqa: E402
from ncm2.ui.pages.security_status_page import SecurityStatusPage  # noqa: E402
from ncm2.ui.presentation import PresentationController  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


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


class _FakeSwitch:
    """记录切换委托；真实注册表更新由 fake 调用既有注册表方法。"""

    def __init__(self, registry: ModeRegistry) -> None:
        self.registry = registry
        self.calls: list[tuple[str, str]] = []

    def switch_to(self, mode: str, authorization: str) -> None:
        self.calls.append((mode, authorization))
        self.registry.switch_to(mode, authorization)


def _db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    return db


# ---------------------------------------------------------------------------
# 1. 模式状态正确展示
# ---------------------------------------------------------------------------


def test_mode_status_displayed(qapp, tmp_path: Path):
    bus = ContextEventBus()
    registry = ModeRegistry("home", "ro", bus=bus)
    page = SecurityStatusPage(registry=registry, grant_service=None, bus=bus)
    assert page._mode_label.text() == "居家"
    assert page._auth_label.text() == "只读"
    assert "可信" in page._state_label.text()


# ---------------------------------------------------------------------------
# 2. 授权等级正确展示
# ---------------------------------------------------------------------------


def test_authorization_level_displayed(qapp, tmp_path: Path):
    bus = ContextEventBus()
    registry = ModeRegistry("office", "rw", bus=bus)
    page = SecurityStatusPage(registry=registry, grant_service=None, bus=bus)
    assert page._mode_label.text() == "办公"
    assert page._auth_label.text() == "读写"


# ---------------------------------------------------------------------------
# 3. 模式变化事件刷新界面
# ---------------------------------------------------------------------------


def test_mode_changed_event_refreshes_page(qapp, tmp_path: Path):
    bus = ContextEventBus()
    registry = ModeRegistry("home", "ro", bus=bus)
    page = SecurityStatusPage(registry=registry, grant_service=None, bus=bus)

    registry.switch_to("office", "ro")

    assert page._mode_label.text() == "办公"
    assert page._auth_label.text() == "只读"


# ---------------------------------------------------------------------------
# 4. 授权范围变化事件刷新界面
# ---------------------------------------------------------------------------


def test_authorization_changed_event_refreshes_page(qapp, tmp_path: Path):
    bus = ContextEventBus()
    registry = ModeRegistry("office", "ro", bus=bus)
    page = SecurityStatusPage(registry=registry, grant_service=None, bus=bus)

    registry.switch_to("office", "rw")

    assert page._mode_label.text() == "办公"
    assert page._auth_label.text() == "读写"


# ---------------------------------------------------------------------------
# 5. 撤销事件刷新对应授权状态
# ---------------------------------------------------------------------------


def test_grant_revoked_event_refreshes_status(qapp, tmp_path: Path):
    bus = ContextEventBus()
    db = _db(tmp_path)
    svc = GrantService(db, bus=bus)
    issued = _issue(svc)
    registry = ModeRegistry("home", "ro", bus=bus)
    page = SecurityStatusPage(registry=registry, grant_service=svc, bus=bus)

    assert page.grant_row_count() == 1
    assert page.grant_status_at(0) == "有效"

    svc.revoke(issued.grant_id, "用户撤销")

    assert page.grant_row_count() == 1
    assert page.grant_status_at(0) == "已撤销"


# ---------------------------------------------------------------------------
# 6. 页面销毁后取消订阅
# ---------------------------------------------------------------------------


def test_subscriptions_cancelled_on_close(qapp, tmp_path: Path):
    bus = ContextEventBus()
    registry = ModeRegistry("home", "ro", bus=bus)
    page = SecurityStatusPage(registry=registry, grant_service=None, bus=bus)
    assert bus.subscriber_count() == 2

    page.close()

    assert bus.subscriber_count() == 0
    assert page.active_subscriptions() == 0


# ---------------------------------------------------------------------------
# 7. 旧事件不覆盖新状态
# ---------------------------------------------------------------------------


def test_stale_event_does_not_override_new_state(qapp, tmp_path: Path):
    bus = ContextEventBus()
    registry = ModeRegistry("home", "ro", bus=bus)
    page = SecurityStatusPage(registry=registry, grant_service=None, bus=bus)

    registry.switch_to("office", "rw")  # 权威代际 +1
    assert page._mode_label.text() == "办公"

    # 直接投递一条低代际陈旧模式事件；代际守卫应丢弃，不重读 / 不覆盖当前展示。
    from ncm2.security.context_events import ContextEvent, MODE_CHANGED

    bus.publish(ContextEvent(
        kind=MODE_CHANGED, version=0, subject="mode", mode="home",
        authorization="ro",
    ))
    assert page._mode_label.text() == "办公"
    assert page._auth_label.text() == "读写"


# ---------------------------------------------------------------------------
# 8. 权威状态不可用显示保守拒绝状态
# ---------------------------------------------------------------------------


def test_unavailable_context_shows_conservative_denied(qapp, tmp_path: Path):
    bus = ContextEventBus()
    registry = ModeRegistry(None, "", available=False, bus=bus)
    page = SecurityStatusPage(registry=registry, grant_service=None, bus=bus)

    assert page._mode_label.text() == "未知"
    assert page._auth_label.text() == "未知"
    assert "不可用" in page._state_label.text()


# ---------------------------------------------------------------------------
# 9. UI 不绕过既有执行入口：切换委托给 ModeSwitchService
# ---------------------------------------------------------------------------


def test_switch_delegates_to_mode_switch_service(qapp, tmp_path: Path):
    bus = ContextEventBus()
    registry = ModeRegistry("home", "ro", bus=bus)
    fake = _FakeSwitch(registry)
    page = SecurityStatusPage(
        registry=registry, grant_service=None, mode_switch=fake, bus=bus,
    )

    direct_calls: list[str] = []
    original = registry.switch_to

    def spy_switch(mode: str, auth: str):
        direct_calls.append(mode)
        return original(mode, auth)

    registry.switch_to = spy_switch  # type: ignore[method-assign]
    page._switch_to("office")

    # 委托经 fake 服务；页面未直接调用注册表切换（spy 只经 fake 内部触发）。
    assert fake.calls == [("office", "ro")]
    # 注册表更新由既有服务链路完成；权威快照已是办公。
    assert registry.snapshot().mode == "office"


# ---------------------------------------------------------------------------
# 10. 未装配切换服务时不放行，也不自行改写状态
# ---------------------------------------------------------------------------


def test_no_service_no_switch_no_fake_state(qapp, tmp_path: Path):
    bus = ContextEventBus()
    registry = ModeRegistry("home", "ro", bus=bus)
    page = SecurityStatusPage(
        registry=registry, grant_service=None, mode_switch=None, bus=bus,
    )

    page._switch_to("office")

    assert "未装配" in page._message.text()
    assert registry.snapshot().mode == "home"


# ---------------------------------------------------------------------------
# 11. 事件丢失 / 订阅不可用时不假定授权有效
# ---------------------------------------------------------------------------


def test_no_bus_does_not_assume_authorized(qapp, tmp_path: Path):
    page = SecurityStatusPage(registry=None, grant_service=None, bus=None)

    assert page._mode_label.text() == "未知"
    assert page._auth_label.text() == "未知"
    assert "未装配" in page._state_label.text()


# ---------------------------------------------------------------------------
# 12. 敏感凭据 / 摘要 / 路径不进入界面
# ---------------------------------------------------------------------------


def test_sensitive_fields_not_shown(qapp, tmp_path: Path):
    bus = ContextEventBus()
    db = _db(tmp_path)
    svc = GrantService(db, bus=bus)
    issued = _issue(svc)
    registry = ModeRegistry("home", "ro", bus=bus)
    page = SecurityStatusPage(registry=registry, grant_service=svc, bus=bus)

    forbidden = {
        issued.preview_digest, issued.param_digest, issued.target_path,
        issued.issuer_ref,
    }
    forbidden.discard("")
    all_text: list[str] = []
    for row in range(page.grant_row_count()):
        for col in range(page._table.columnCount()):
            item = page._table.item(row, col)
            if item is not None:
                all_text.append(item.text())
    blob = "\n".join(all_text)
    for secret in forbidden:
        assert secret not in blob


# ---------------------------------------------------------------------------
# R1-1. 非 GUI 工作线程发布 MODE_CHANGED：刷新投递到 GUI 线程
# ---------------------------------------------------------------------------


def test_mode_changed_from_worker_thread_queued_to_gui(qapp, tmp_path: Path):
    bus = ContextEventBus()
    registry = ModeRegistry("home", "ro", bus=bus)
    page = SecurityStatusPage(registry=registry, grant_service=None, bus=bus)
    main_tid = threading.get_ident()
    worker_tid: list[int] = []

    def worker() -> None:
        worker_tid.append(threading.get_ident())
        registry.switch_to("office", "ro")

    t = threading.Thread(target=worker)
    t.start()
    t.join()
    # 队列槽位尚未执行前，不允许在发布线程直接刷控件；交回 GUI 线程事件循环处理。
    qapp.processEvents()

    assert page._mode_label.text() == "办公"
    assert page.last_context_thread() == main_tid
    assert worker_tid[0] != main_tid


# ---------------------------------------------------------------------------
# R1-2. 非 GUI 工作线程发布 GRANT_REVOKED：授权列表刷新投递到 GUI 线程
# ---------------------------------------------------------------------------


def test_revoke_from_worker_thread_queued_to_gui(qapp, tmp_path: Path):
    bus = ContextEventBus()
    db = _db(tmp_path)
    svc = GrantService(db, bus=bus)
    issued = _issue(svc)
    registry = ModeRegistry("home", "ro", bus=bus)
    page = SecurityStatusPage(registry=registry, grant_service=svc, bus=bus)
    main_tid = threading.get_ident()
    worker_tid: list[int] = []

    def worker() -> None:
        worker_tid.append(threading.get_ident())
        svc.revoke(issued.grant_id, "用户撤销")

    t = threading.Thread(target=worker)
    t.start()
    t.join()
    qapp.processEvents()

    assert page.grant_status_at(0) == "已撤销"
    assert page.last_grants_thread() == main_tid
    assert worker_tid[0] != main_tid


# ---------------------------------------------------------------------------
# R1-3. 页面关闭后，待处理刷新不访问已销毁控件
# ---------------------------------------------------------------------------


def test_pending_refresh_after_close_does_not_touch_widget(qapp, tmp_path: Path):
    bus = ContextEventBus()
    registry = ModeRegistry("home", "ro", bus=bus)
    page = SecurityStatusPage(registry=registry, grant_service=None, bus=bus)

    page.close()
    # 模拟已排队但尚未执行的刷新请求；关闭标记应让槽位直接返回，不触碰控件。
    page._sig_refresh_grants.emit()
    page._sig_refresh_context.emit(1)
    qapp.processEvents()

    assert page.grant_row_count() == 0


# ---------------------------------------------------------------------------
# R1-4. 正常空授权列表有明确空状态
# ---------------------------------------------------------------------------


class _FakeGrants:
    def __init__(self, records: list[object] | None = None, fail: bool = False):
        self._records = list(records or [])
        self.fail = fail

    def list_grants(self) -> list[object]:
        if self.fail:
            raise RuntimeError("读取失败 /secret/path digest abc")
        return list(self._records)


def test_empty_grant_list_shows_explicit_empty_state(qapp, tmp_path: Path):
    registry = ModeRegistry("home", "ro")
    page = SecurityStatusPage(
        registry=registry, grant_service=_FakeGrants([]), bus=None,
    )
    assert page.grant_row_count() == 0
    assert page.grants_hint_text() == "当前没有授权记录"


# ---------------------------------------------------------------------------
# R1-5. list_grants() 抛异常有明确错误状态
# ---------------------------------------------------------------------------


def test_grant_list_failure_shows_explicit_error_state(qapp, tmp_path: Path):
    registry = ModeRegistry("home", "ro")
    page = SecurityStatusPage(
        registry=registry, grant_service=_FakeGrants(fail=True), bus=None,
    )
    assert page.grant_row_count() == 0
    assert page.grants_hint_text() == "授权列表读取失败（保守呈现）"


# ---------------------------------------------------------------------------
# R1-6. 读取失败后恢复成功，错误状态消失并展示真实记录
# ---------------------------------------------------------------------------


def test_grant_list_recovery_clears_error_and_shows_records(qapp, tmp_path: Path):
    record = SimpleNamespace(
        grant_id="g1", action="cloud_upload", scope="selected",
        task_id="task-1", status="issued", reject_reason="—",
    )
    fake = _FakeGrants([record], fail=True)
    registry = ModeRegistry("home", "ro")
    page = SecurityStatusPage(registry=registry, grant_service=fake, bus=None)
    assert page.grants_hint_text() == "授权列表读取失败（保守呈现）"

    fake.fail = False
    page._refresh_grants()

    assert page.grants_hint_text() == ""
    assert page.grant_row_count() == 1
    assert page.grant_status_at(0) == "有效"


# ---------------------------------------------------------------------------
# R1-7. 拒绝原因自由文本经既有脱敏机制，敏感路径 / 摘要不进入界面
# ---------------------------------------------------------------------------


def test_reject_reason_sanitized_through_presentation(qapp, tmp_path: Path):
    record = SimpleNamespace(
        grant_id="g1", action="cloud_upload", scope="selected",
        task_id="task-1", status="rejected",
        reject_reason="/secret/upload/path digest abc123",
    )
    fake = _FakeGrants([record])
    registry = ModeRegistry("home", "ro")
    page = SecurityStatusPage(
        registry=registry, grant_service=fake, bus=None,
        presentation=PresentationController(privacy=True),
    )
    cell = page._table.item(0, 5).text()
    assert "/secret/upload/path" not in cell
    assert "digest" not in cell
    assert "abc123" not in cell
