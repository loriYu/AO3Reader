"""操作记录页（批次 B4/B5）：只读展示本地整理留痕，并提供受控撤销入口。

- 记录来自 ``LibraryWriter.list_records``；本页不直连数据库会话；
- 撤销只对状态成功、且尚未撤销的记录开放；撤销前由 writer 核对现状，
  记录之后若已被新修改则阻止覆盖。
"""

from __future__ import annotations

import json
from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...library.writer import LibraryWriter
from ...security import Action, Category, Scope
from ..presentation import ENTRY_UNAVAILABLE, is_entry_enabled, is_entry_visible

_COLUMNS = ("时间", "类型", "资料", "变更摘要", "状态", "撤销")

_OP_TYPE_LABELS = {
    "edit_single": "单条编辑",
    "batch_completion": "批量改完结",
    "batch_rating": "批量改分级",
    "batch_tags": "批量替换标签",
    "undo": "撤销",
}


def _fmt_time(value) -> str:
    if value is None:
        return "—"
    try:
        return value.strftime("%Y-%m-%d %H:%M")
    except (AttributeError, ValueError):
        return str(value)


def _summary(field_changes: str) -> str:
    try:
        data: dict[str, Any] = json.loads(field_changes) if field_changes else {}
    except json.JSONDecodeError:
        return "—"
    parts = []
    for field, change in data.items():
        if isinstance(change, dict) and "before" in change and "after" in change:
            parts.append(f"{field}: {change['before']}→{change['after']}")
        else:
            parts.append(str(field))
    return "；".join(parts) or "—"


class RecordsPage(QWidget):
    """本地整理操作记录页。"""

    def __init__(
        self,
        writer: LibraryWriter,
        parent: QWidget | None = None,
        on_undo: Callable[[str], bool] | None = None,
        presentation: object | None = None,
    ) -> None:
        super().__init__(parent)
        self._writer = writer
        # 生产形态由外层编排（经可信任务入口登记授权 → 确认入队）；未注入回调时
        # 回退隔离旧链直调 writer，仅用于隔离测试形态兼容。
        self._on_undo_callback = on_undo
        self._pres = presentation
        self._records: list = []
        self._build_ui()
        self.refresh()

    def refresh_presentation(self) -> None:
        """隐私模式 / 准入结论变化后由主窗口触发刷新（D6-D）。"""
        self.refresh()

    def _apply_entry_states(self) -> None:
        if self._pres is None:
            return
        state = self._pres.entry_state(
            action=Action.METADATA_WRITE, category=Category.LOCAL, scope=Scope.SINGLE,
        )
        if state == ENTRY_UNAVAILABLE:
            return
        self.undo_btn.setVisible(is_entry_visible(state))
        self.undo_btn.setEnabled(is_entry_enabled(state))

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        top = QHBoxLayout()
        title = QLabel("操作记录")
        title.setObjectName("Title")
        top.addWidget(title)
        top.addStretch(1)
        self.undo_btn = QPushButton("撤销选中记录")
        self.undo_btn.clicked.connect(self._on_undo)
        top.addWidget(self.undo_btn)
        root.addLayout(top)

        self.table = QTableWidget(0, len(_COLUMNS))
        self.table.setHorizontalHeaderLabels(_COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(False)
        root.addWidget(self.table, stretch=1)

        self.stat_label = QLabel("")
        self.stat_label.setObjectName("Stat")
        root.addWidget(self.stat_label)

    def refresh(self) -> None:
        try:
            self._records = self._writer.list_records()
        except Exception as exc:  # noqa: BLE001 - 界面兜底
            self.table.setRowCount(0)
            if self._pres is not None and self._pres.privacy_enabled:
                self.stat_label.setText(self._pres.error_text(str(exc)))
            else:
                self.stat_label.setText(f"读取记录失败：{exc}")
            return
        self.table.setRowCount(0)
        for rec in self._records:
            row = self.table.rowCount()
            self.table.insertRow(row)
            undo_state = "已撤销" if rec.undone_at is not None else ("可撤销" if rec.can_undo else "—")
            if self._pres is not None:
                label = self._pres.mask_label(rec.title or rec.book_id)
                summary = self._pres.change_summary(_summary(rec.field_changes))
            else:
                label = rec.title or rec.book_id
                summary = _summary(rec.field_changes)
            values = (
                _fmt_time(rec.created_at),
                _OP_TYPE_LABELS.get(rec.op_type, rec.op_type),
                label,
                summary,
                rec.status,
                undo_state,
            )
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(row, col, item)
        if self._pres is not None:
            self.stat_label.setText(self._pres.stat_line(len(self._records)))
        else:
            self.stat_label.setText(f"共 {len(self._records)} 条记录")
        self._apply_entry_states()

    def _selected_record(self):
        row = self.table.currentRow()
        if row < 0 or row >= len(self._records):
            return None
        return self._records[row]

    def _on_undo(self) -> None:
        rec = self._selected_record()
        if rec is None:
            return
        if not rec.can_undo:
            QMessageBox.information(self, "不可撤销", "该记录已撤销或不是成功的本地修改。")
            return
        label = (self._pres.mask_label(rec.title or rec.book_id)
                 if self._pres is not None else (rec.title or rec.book_id))
        confirm = QMessageBox.question(
            self, "确认撤销", f"撤销《{label}》的本次修改？"
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        if self._on_undo_callback is not None:
            try:
                accepted = self._on_undo_callback(rec.op_id)
            except Exception as exc:  # 授权链路异常：不产生副作用，回到记录页
                detail = str(exc) or "授权链路异常，未受理撤销"
                if self._pres is not None and self._pres.privacy_enabled:
                    detail = self._pres.error_text(str(exc))
                QMessageBox.warning(self, "撤销失败", detail)
                self.refresh()
                return
            if accepted:
                QMessageBox.information(self, "已受理", "撤销已提交，结果可在任务中心查看。")
            else:
                QMessageBox.warning(self, "撤销失败", "授权链路未受理本次撤销。")
            self.refresh()
            return
        result = self._writer.undo(rec.op_id)
        if result.ok:
            QMessageBox.information(self, "已撤销", "资料已恢复到修改前的值。")
            self.refresh()
        else:
            detail = result.reason or "未知原因"
            if self._pres is not None and self._pres.privacy_enabled:
                detail = self._pres.error_text(result.reason)
            QMessageBox.warning(self, "撤销失败", detail)
            self.refresh()
