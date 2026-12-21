"""任务中心只读页（批次 A5）。

直接复用 M6 ``TaskReader``（底层 ``TaskRepository``）展示任务数据；本页不提供
启动 / 取消 / 重试等任何可能触发文件副作用的操作，也不重写任务调度器。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...library.tasks_reader import TaskReader
from ...tasks.status import TaskStatus


def _fmt_time(value) -> str:
    if value is None:
        return "—"
    try:
        return value.strftime("%Y-%m-%d %H:%M")
    except (AttributeError, ValueError):
        return str(value)


_COLUMNS = (
    "任务名称", "类型", "状态", "阶段", "进度", "结果摘要", "错误信息",
    "创建时间", "开始时间", "结束时间",
)


class TasksPage(QWidget):
    """任务中心只读展示页。"""

    def __init__(self, reader: TaskReader, parent: QWidget | None = None,
                 presentation: object | None = None) -> None:
        super().__init__(parent)
        self._reader = reader
        self._pres = presentation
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
                _fmt_time(task.finished_at),
            )
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(row, col, item)
        if self._pres is not None:
            self.stat_label.setText(self._pres.stat_line(len(tasks)))
        else:
            self.stat_label.setText(f"共 {len(tasks)} 个任务")

    @staticmethod
    def _progress(done: int, total: int) -> str:
        if total <= 0:
            return "—"
        return f"{done}/{total}"
