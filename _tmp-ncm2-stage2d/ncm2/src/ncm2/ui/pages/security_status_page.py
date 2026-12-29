"""D-γ 模式切换与授权交互界面（权限与状态页）。

职责边界（严格沿用既有安全链，不另造授权状态）：

- 本页只做**状态呈现与既有服务入口的接线**：当前模式、授权等级 / 范围、授权记录
  状态、被阻止原因；不在 UI 层自行判定危险操作是否获准。
- 模式 / 授权状态一律以 ``ModeRegistry.snapshot()`` 与 ``GrantService.list_grants()``
  当场读取的权威状态为准；D-β 事件只用于触发"重新读取权威状态"，事件载荷本身不作为
  授权凭证，也不覆盖重读结果。
- 实际模式切换经既有 ``ModeSwitchService`` 入口执行；本页不直接改写注册表、不直连
  授权服务签发 / 占用 / 撤销。
- 本页不实现生产权威来源接入（归 D-δ）；不解除 UV-7 / UV-10。

事件口径：
- 订阅 ``MODE_CHANGED`` / ``AUTHORIZATION_CHANGED`` / ``GRANT_REVOKED``；页面销毁时
  取消订阅。
- 模式 / 范围事件携带 ``mode_version``，按代际丢弃旧版本事件；``GRANT_REVOKED`` 的
  ``version=0`` 是当前既定语义，不与模式版本做全局递增比较，按事件类型 + ``grant_id`` 处理。
"""

from __future__ import annotations

import threading
from typing import Any, Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...security.context_events import (
    AUTHORIZATION_CHANGED,
    GRANT_REVOKED,
    MODE_CHANGED,
    Subscription,
)

# 授权记录状态 → 展示标签（纯展示层映射，不改变库内状态）。
_STATUS_LABELS = {
    "requested": "待签发",
    "pending_confirm": "待确认",
    "issued": "有效",
    "consumed": "已消费",
    "rejected": "已拒绝",
    "revoked": "已撤销",
    "expired": "已过期",
    "mismatch": "已漂移",
}

_MODE_LABELS = {"home": "居家", "office": "办公"}
_AUTH_LABELS = {"rw": "读写", "ro": "只读"}

_COLUMNS = ("授权标识", "动作", "范围", "关联任务", "状态", "说明")


class SecurityStatusPage(QWidget):
    """模式 / 授权状态页：权威状态展示 + 既有模式切换入口。"""

    # 跨线程刷新请求：事件回调可能在任务工作线程执行，绝不直接触碰控件；
    # 通过 Qt 队列信号把重读请求投递到页面所属 GUI 线程执行。
    _sig_refresh_context = Signal(int)
    _sig_refresh_grants = Signal()

    def __init__(
        self,
        *,
        registry: Any = None,
        grant_service: Any = None,
        mode_switch: Any = None,
        bus: Any = None,
        presentation: Any = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._registry = registry
        self._grants = grant_service
        self._mode_switch = mode_switch
        self._bus = bus
        self._pres = presentation

        self._subscriptions: list[Subscription] = []
        self._known_version = -1
        self._closed = False
        # 测试可观察：最后一次 GUI 线程刷新所在线程标识（无刷新为 None）。
        self._last_context_thread: Optional[int] = None
        self._last_grants_thread: Optional[int] = None

        self._sig_refresh_context.connect(self._refresh_context_versioned)
        self._sig_refresh_grants.connect(self._refresh_grants)

        self._build_ui()
        self._subscribe_events()
        self._refresh()

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        title = QLabel("权限与模式")
        title.setObjectName("SecurityTitle")
        root.addWidget(title)

        info = QGridLayout()
        info.setHorizontalSpacing(8)
        info.setVerticalSpacing(16)
        self._mode_label = QLabel("—")
        self._auth_label = QLabel("—")
        self._state_label = QLabel("—")
        self._version_label = QLabel("—")
        self._source_label = QLabel("—")
        info.addWidget(QLabel("当前模式："), 0, 0)
        info.addWidget(self._mode_label, 0, 1)
        info.addWidget(QLabel("授权等级："), 1, 0)
        info.addWidget(self._auth_label, 1, 1)
        info.addWidget(QLabel("可信状态："), 2, 0)
        info.addWidget(self._state_label, 2, 1)
        info.addWidget(QLabel("模式代际："), 3, 0)
        info.addWidget(self._version_label, 3, 1)
        info.addWidget(QLabel("模式来源："), 4, 0)
        info.addWidget(self._source_label, 4, 1)
        root.addLayout(info)

        buttons = QHBoxLayout()
        self._btn_home = QPushButton("切换到居家")
        self._btn_office = QPushButton("切换到办公")
        self._btn_home.clicked.connect(lambda: self._switch_to("home"))
        self._btn_office.clicked.connect(lambda: self._switch_to("office"))
        buttons.addWidget(self._btn_home)
        buttons.addWidget(self._btn_office)
        buttons.addStretch(1)
        root.addLayout(buttons)

        self._message = QLabel("")
        self._message.setObjectName("SecurityMessage")
        root.addWidget(self._message)

        self._table = QTableWidget(0, len(_COLUMNS))
        self._table.setObjectName("SecurityGrantTable")
        self._table.setHorizontalHeaderLabels(list(_COLUMNS))
        self._table.setColumnWidth(0, 160)
        self._table.setColumnWidth(1, 120)
        self._table.setColumnWidth(2, 90)
        self._table.setColumnWidth(3, 120)
        self._table.setColumnWidth(4, 90)
        self._table.setColumnWidth(5, 220)
        root.addWidget(self._table)

        self._grants_hint = QLabel("")
        self._grants_hint.setObjectName("SecurityGrantHint")
        root.addWidget(self._grants_hint)

    # ------------------------------------------------------------------ 事件订阅

    def _subscribe_events(self) -> None:
        if self._bus is None:
            return
        self._subscriptions.append(
            self._bus.subscribe(self._on_context_event, kinds=[MODE_CHANGED, AUTHORIZATION_CHANGED])
        )
        self._subscriptions.append(
            self._bus.subscribe(self._on_revoke_event, kinds=[GRANT_REVOKED])
        )

    def _on_context_event(self, event: Any) -> None:
        """模式 / 范围事件回调（可能在发布线程执行）：只投递刷新请求，不触碰控件。

        代际过滤与权威重读在 GUI 线程槽位完成；事件载荷仅为通知，不作授权凭证。
        """
        try:
            self._sig_refresh_context.emit(int(event.version))
        except Exception:  # noqa: BLE001 - 回调异常不外泄，总线侧已隔离其他订阅者
            pass

    def _on_revoke_event(self, event: Any) -> None:
        """撤销事件回调（可能在发布线程执行）：只投递授权列表刷新请求。

        ``version=0`` 是撤销事件既定语义，不与模式代际比较；不在此触碰控件。
        """
        try:
            self._sig_refresh_grants.emit()
        except Exception:  # noqa: BLE001
            pass

    def _unsubscribe_all(self) -> None:
        for sub in self._subscriptions:
            sub.unsubscribe()
        self._subscriptions.clear()

    def closeEvent(self, event: Any) -> None:  # noqa: D401 - Qt 生命周期钩子
        """页面销毁时取消订阅并置关闭标记；排队待执行的刷新请求不再访问控件。"""
        self._closed = True
        self._unsubscribe_all()
        super().closeEvent(event)

    # ------------------------------------------------------------------ 权威读取

    def _refresh(self) -> None:
        self._refresh_context()
        self._refresh_grants()

    def _refresh_context_versioned(self, version: int) -> None:
        """GUI 线程槽位：模式 / 范围事件的代际过滤 + 权威重读。"""
        if self._closed:
            return
        if version < self._known_version:
            return
        self._known_version = version
        self._refresh_context()

    def _refresh_context(self) -> None:
        if self._closed:
            return
        self._last_context_thread = threading.get_ident()
        if self._registry is None:
            self._mode_label.setText("未知")
            self._auth_label.setText("未知")
            self._state_label.setText("上下文未装配（保守拒绝）")
            self._version_label.setText("—")
            self._source_label.setText("—")
            return
        try:
            snap = self._registry.snapshot()
        except Exception:  # noqa: BLE001 - 读取失败按不可用保守呈现，不伪造 home/rw
            self._mode_label.setText("未知")
            self._auth_label.setText("未知")
            self._state_label.setText("上下文读取失败（保守拒绝）")
            self._version_label.setText("—")
            self._source_label.setText("—")
            return

        if not snap.available:
            self._mode_label.setText("未知")
            self._auth_label.setText("未知")
            self._state_label.setText("上下文不可用（保守拒绝）")
            self._version_label.setText(str(snap.mode_version))
            self._source_label.setText("—")
            return

        self._mode_label.setText(_MODE_LABELS.get(snap.mode, "未知"))
        self._auth_label.setText(_AUTH_LABELS.get(snap.authorization, "未知"))
        self._state_label.setText("可信")
        self._version_label.setText(str(snap.mode_version))
        self._source_label.setText(snap.raw_mode or "未知")
        self._known_version = max(self._known_version, snap.mode_version)

    def _refresh_grants(self) -> None:
        if self._closed:
            return
        self._last_grants_thread = threading.get_ident()
        self._table.setRowCount(0)
        if self._grants is None:
            self._grants_hint.setText("授权服务未装配")
            return
        try:
            records = self._grants.list_grants()
        except Exception:  # noqa: BLE001 - 读取失败明确报错，不以空表冒充成功
            self._grants_hint.setText("授权列表读取失败（保守呈现）")
            return
        if not records:
            self._grants_hint.setText("当前没有授权记录")
            return
        self._grants_hint.setText("")
        for record in records:
            row = self._table.rowCount()
            self._table.insertRow(row)
            self._set_cell(row, 0, record.grant_id)
            self._set_cell(row, 1, str(record.action or "—"))
            self._set_cell(row, 2, str(record.scope or "—"))
            self._set_cell(row, 3, str(record.task_id or "—"))
            self._set_cell(row, 4, _STATUS_LABELS.get(record.status, "未知"))
            self._set_cell(row, 5, self._safe_reason(record.reject_reason))

    def _set_cell(self, row: int, col: int, text: str) -> None:
        item = QTableWidgetItem(text)
        self._table.setItem(row, col, item)

    # ------------------------------------------------------------------ 既有入口

    def _switch_to(self, target_mode: str) -> None:
        """经既有 ModeSwitchService 切换；UI 不直接改注册表，不自行判定准入。"""
        self._message.setText("")
        if self._mode_switch is None:
            self._message.setText("模式切换服务未装配，不能切换。")
            return
        current_auth = "ro"
        if self._registry is not None:
            try:
                current_auth = self._registry.snapshot().authorization or "ro"
            except Exception:  # noqa: BLE001
                current_auth = "ro"
        try:
            self._mode_switch.switch_to(target_mode, current_auth)
        except Exception as exc:  # noqa: BLE001 - 阻止原因经脱敏文案呈现，不旁路泄露细节
            self._message.setText(self._safe_error(exc))
            return
        self._refresh()

    def _safe_error(self, exc: Exception) -> str:
        if self._pres is not None:
            return self._pres.error_text(str(exc))
        return "操作被阻止"

    def _safe_reason(self, text: Any) -> str:
        """拒绝原因等自由文本：经既有 PresentationController 脱敏，不另造平行机制。"""
        if self._pres is not None:
            return self._pres.error_text(text)
        return str(text or "—")

    # ---- 测试可观察接口 ----

    def active_subscriptions(self) -> int:
        return len(self._subscriptions)

    def grant_row_count(self) -> int:
        return self._table.rowCount()

    def grant_status_at(self, row: int) -> str:
        item = self._table.item(row, 4)
        return item.text() if item is not None else ""

    def grants_hint_text(self) -> str:
        return self._grants_hint.text()

    def last_context_thread(self) -> Optional[int]:
        return self._last_context_thread

    def last_grants_thread(self) -> Optional[int]:
        return self._last_grants_thread
