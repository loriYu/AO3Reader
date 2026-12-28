"""任务中心页（B2-a）。

展示复用 M6 ``TaskReader``（底层 ``TaskRepository``）；本地动作（取消 / 失败重试 /
查看详情 / 清理已结束记录）经注入的 ``TaskActionService`` 编排，所有写侧动作在
服务层过审计门禁。未装配动作服务时，动作按钮禁用，页面退化为只读。

边界：不提供云端任务重试 / 取消、压缩包密码续跑；清理记录只删任务记录，不删书籍
与磁盘文件。
"""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ...library.tasks_reader import TaskReader
from ...tasks.status import TaskStatus

_CANCELABLE = {TaskStatus.PENDING.value, TaskStatus.QUEUED.value, TaskStatus.RUNNING.value}
_RETRYABLE = {TaskStatus.FAILED.value}


def _fmt_time(value) -> str:
    if value is None:
        return "—"
    try:
        return value.strftime("%Y-%m-%d %H:%M")
    except (AttributeError, ValueError):
        return str(value)


_COLUMNS = (
    "任务名称", "类型", "状态", "阶段", "进度", "结果摘要", "错误信息",
    "创建时间", "开始时间", "结束时间", "尝试",
)


def _mask_node(pres: Any, value: Any) -> Any:
    """递归脱敏展示副本：字典 / 列表 / 字符串逐层走既有呈现规则。

    只变换交给界面的副本，不回写数据库；隐私关闭或未注入呈现控制器时原样返回。
    字典键为字段名，保留结构；仅对字符串值与列表元素做脱敏。
    """
    if pres is None or not getattr(pres, "privacy_enabled", False):
        return value
    if isinstance(value, dict):
        return {key: _mask_node(pres, item) for key, item in value.items()}
    if isinstance(value, list):
        return [_mask_node(pres, item) for item in value]
    if isinstance(value, str):
        return pres.mask_label(value)
    return value


class TaskDetailDialog(QDialog):
    """只读任务详情对话框：结果 / 错误 / 事件 / 日志，消息随呈现规则脱敏。"""

    def __init__(
        self,
        detail: dict[str, Any],
        parent: QWidget | None = None,
        presentation: Any = None,
    ) -> None:
        super().__init__(parent)
        self._pres = presentation
        self.setWindowTitle("任务详情")
        self.resize(640, 520)
        layout = QVBoxLayout(self)

        head_name = self._label(detail.get("name"))
        head = QLabel(
            f"{head_name}　[{detail.get('status') or ''}]"
            f"　{detail.get('task_type') or ''}"
        )
        head.setObjectName("Title")
        layout.addWidget(head)

        body = QTextEdit()
        body.setReadOnly(True)
        body.setPlainText(self._render(detail))
        layout.addWidget(body, stretch=1)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

    # ---- 呈现规则（与列表页同一套 PresentationController）----

    def _label(self, text: Any) -> str:
        if self._pres is not None:
            return self._pres.mask_label(text)
        return "" if text is None else str(text)

    def _error(self, text: Any) -> str:
        if self._pres is not None:
            return self._pres.error_text(text)
        return "" if text is None else str(text)

    def _summary(self, text: Any) -> str:
        if self._pres is not None:
            return self._pres.summary(text)
        return "" if text is None else str(text)

    def _render(self, detail: dict[str, Any]) -> str:
        lines: list[str] = []
        lines.append(f"标识：{detail.get('task_id', '')}")
        lines.append(f"阶段：{detail.get('stage') or '—'}")
        lines.append(
            f"进度：{detail.get('progress_done', 0)}/{detail.get('progress_total', 0)}"
        )
        lines.append(f"尝试次数：{detail.get('attempts', 0)}")
        if detail.get("message"):
            lines.append(f"说明：{self._label(detail['message'])}")
        if detail.get("error_message"):
            lines.append(
                f"错误：{detail.get('error_code') or ''} {self._error(detail['error_message'])}".strip()
            )
        result = detail.get("result") or {}
        if result:
            lines.append(f"终态：{result.get('outcome') or '—'}")
            if result.get("summary"):
                lines.append(f"结果摘要：{self._summary(result['summary'])}")
            detail_payload = _mask_node(self._pres, result.get("detail") or {})
            if detail_payload:
                lines.append("结果明细：")
                lines.append(json.dumps(
                    detail_payload, ensure_ascii=False, indent=2, default=str,
                ))
        lines.append("")

        events = detail.get("events") or []
        if events:
            lines.append("—— 事件 ——")
            for ev in events:
                lines.append(
                    f"{_fmt_time(ev.get('created_at'))}　"
                    f"{ev.get('from_status') or '—'} → {ev.get('to_status')}　{self._label(ev.get('message'))}"
                )
        logs = detail.get("logs") or []
        if logs:
            lines.append("")
            lines.append("—— 日志 ——")
            for log in logs:
                lines.append(
                    f"{_fmt_time(log.get('created_at'))}　[{log.get('level') or 'info'}] "
                    f"{log.get('stage') or ''}　{self._label(log.get('message'))}"
                )
        return "\n".join(lines)


class TasksPage(QWidget):
    """任务中心展示 + 本地动作页。"""

    # 跳转待整理（待确认）页面；由主窗口连接到栈切换。
    goto_confirm = Signal()

    def __init__(
        self,
        reader: TaskReader,
        parent: QWidget | None = None,
        presentation: object | None = None,
        action: object | None = None,
    ) -> None:
        super().__init__(parent)
        self._reader = reader
        self._pres = presentation
        self._action = action
        self._build_ui()
        self.refresh()

    def refresh_presentation(self) -> None:
        """隐私模式 / 准入结论变化后由主窗口触发刷新（D6-D）。"""
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel("任务中心")
        title.setObjectName("Title")
        top.addWidget(title)
        top.addStretch(1)

        self.status_combo = QComboBox()
        self.status_combo.addItem("状态：全部", None)
        for status in TaskStatus:
            self.status_combo.addItem(status.value, status.value)
        self.status_combo.currentIndexChanged.connect(self.refresh)
        top.addWidget(self.status_combo)

        self.detail_btn = QPushButton("详情")
        self.cancel_btn = QPushButton("取消")
        self.retry_btn = QPushButton("重试")
        self.clear_btn = QPushButton("清理已结束")
        for button in (self.detail_btn, self.cancel_btn, self.retry_btn, self.clear_btn):
            button.setEnabled(self._action is not None)
            top.addWidget(button)
        self.detail_btn.clicked.connect(self._show_detail)
        self.cancel_btn.clicked.connect(self._cancel_selected)
        self.retry_btn.clicked.connect(self._retry_selected)
        self.clear_btn.clicked.connect(self._clear_finished)

        self.confirm_btn = QPushButton("去待确认")
        self.confirm_btn.clicked.connect(self.goto_confirm.emit)
        top.addWidget(self.confirm_btn)

        root.addLayout(top)

        self.table = QTableWidget(0, len(_COLUMNS))
        self.table.setHorizontalHeaderLabels(_COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.itemSelectionChanged.connect(self._refresh_actions)
        root.addWidget(self.table, stretch=1)

        self.stat_label = QLabel("")
        self.stat_label.setObjectName("Stat")
        root.addWidget(self.stat_label)

    def refresh(self) -> None:
        status = self.status_combo.currentData()
        try:
            tasks = self._reader.list_tasks(status=status)
        except Exception as exc:  # noqa: BLE001 - 界面层兜底
            self.table.setRowCount(0)
            if self._pres is not None and self._pres.privacy_enabled:
                self.stat_label.setText(self._pres.error_text(str(exc)))
            else:
                self.stat_label.setText(f"读取任务失败：{exc}")
            return

        self.table.setRowCount(0)
        for task in tasks:
            row = self.table.rowCount()
            self.table.insertRow(row)
            progress = self._progress(task.progress_done, task.progress_total)
            if self._pres is not None:
                name = self._pres.mask_label(task.name)
                summary = self._pres.mask_label(task.result_summary or task.message)
                error_msg = self._pres.error_text(task.error_message)
                error = " · ".join(p for p in (task.error_code, error_msg) if p) or "—"
            else:
                error = " · ".join(p for p in (task.error_code, task.error_message) if p) or "—"
                name, summary = task.name, task.result_summary or task.message or "—"
            values = (
                name, task.task_type, task.status, task.stage or "—", progress,
                summary or "—", error,
                _fmt_time(task.created_at), _fmt_time(task.started_at),
                _fmt_time(task.finished_at), str(int(task.attempts or 0)),
            )
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(row, col, item)
            self.table.item(row, 0).setData(Qt.UserRole, task.task_id)
        if self._pres is not None:
            self.stat_label.setText(self._pres.stat_line(len(tasks)))
        else:
            self.stat_label.setText(f"共 {len(tasks)} 个任务")
        self._refresh_actions()

    # ---- 动作 ----

    def _selected_task_id(self) -> str | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(Qt.UserRole) if item is not None else None

    def _selected_status(self) -> str:
        row = self.table.currentRow()
        if row < 0:
            return ""
        item = self.table.item(row, 2)
        return item.text() if item is not None else ""

    def _refresh_actions(self) -> None:
        if self._action is None:
            self.cancel_btn.setEnabled(False)
            self.retry_btn.setEnabled(False)
            self.detail_btn.setEnabled(False)
            self.clear_btn.setEnabled(False)
            return
        status = self._selected_status()
        has_selection = self._selected_task_id() is not None
        self.detail_btn.setEnabled(has_selection)
        self.cancel_btn.setEnabled(has_selection and status in _CANCELABLE)
        self.retry_btn.setEnabled(has_selection and status in _RETRYABLE)
        self.clear_btn.setEnabled(True)

    def _show_detail(self) -> None:
        if self._action is None:
            return
        task_id = self._selected_task_id()
        if not task_id:
            return
        try:
            detail = self._action.detail(task_id)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "读取详情失败", str(exc))
            return
        TaskDetailDialog(detail, self, presentation=self._pres).exec()

    def _cancel_selected(self) -> None:
        if self._action is None:
            return
        task_id = self._selected_task_id()
        if not task_id:
            return
        try:
            self._action.cancel(task_id)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "取消失败", str(exc))
            return
        self.refresh()

    def _retry_selected(self) -> None:
        if self._action is None:
            return
        task_id = self._selected_task_id()
        if not task_id:
            return
        try:
            result = self._action.retry_failed(task_id)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "重试失败", str(exc))
            return
        QMessageBox.information(
            self, "已重试", f"已登记新任务 {result.get('new_task_id', '')}。"
        )
        self.refresh()

    def _clear_finished(self) -> None:
        if self._action is None:
            return
        confirm = QMessageBox.question(
            self, "清理已结束任务",
            "仅清理已结束任务的记录（事件 / 日志 / 结果），不删除书籍与磁盘文件。是否继续？",
        )
        if confirm != QMessageBox.Yes:
            return
        try:
            result = self._action.clear_finished()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "清理失败", str(exc))
            return
        QMessageBox.information(self, "清理完成", f"已清理 {result.get('removed', 0)} 条记录。")
        self.refresh()

    @staticmethod
    def _progress(done: int, total: int) -> str:
        if total <= 0:
            return "—"
        return f"{done}/{total}"
