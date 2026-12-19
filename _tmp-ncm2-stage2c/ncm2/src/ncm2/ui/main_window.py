"""主窗口：导航骨架 + 内容区统一页面切换（批次 A1）。

结构：左侧导航栏，右侧 ``QStackedWidget`` 内容区。导航只挂一级主页面；详情页由
列表交互切入，不占导航位，为后续专题页面保留扩展位置。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QWidget,
)

from ..library.reader import LibraryReader
from ..library.tasks_reader import TaskReader
from .dialogs import BatchEditDialog, EditBookDialog
from .pages import DetailPage, LibraryPage, RecordsPage, TasksPage

# 栈内页面索引。
_PAGE_LIBRARY = 0
_PAGE_DETAIL = 1
_PAGE_TASKS = 2
_PAGE_RECORDS = 3

# 导航项 -> 栈索引。
_NAV_ITEMS = (
    ("资料", _PAGE_LIBRARY),
    ("任务中心", _PAGE_TASKS),
    ("操作记录", _PAGE_RECORDS),
)


class MainWindow(QMainWindow):
    """NCM 2.0 批次 A 主窗口。"""

    def __init__(
        self,
        library_reader: LibraryReader,
        task_reader: TaskReader,
        *,
        writer=None,
        repo=None,
        scheduler=None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("NCM2")
        self.resize(1080, 720)

        self._library_reader = library_reader
        self._task_reader = task_reader
        self._writer = writer
        self._repo = repo
        self._scheduler = scheduler
        self._current_detail = None

        central = QWidget()
        self.setCentralWidget(central)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.nav = QListWidget()
        self.nav.setObjectName("NavPanel")
        self.nav.setFixedWidth(176)
        self.nav.setFocusPolicy(Qt.NoFocus)
        nav_items = (
            _NAV_ITEMS if writer is not None
            else tuple(n for n in _NAV_ITEMS if n[1] != _PAGE_RECORDS)
        )
        for label, index in nav_items:
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, index)
            self.nav.addItem(item)
        self.nav.currentRowChanged.connect(self._on_nav_changed)
        layout.addWidget(self.nav)

        self.stack = QStackedWidget()
        self.library_page = LibraryPage(library_reader)
        self.detail_page = DetailPage()
        self.tasks_page = TasksPage(task_reader)
        self.records_page = RecordsPage(writer) if writer is not None else None
        self.stack.addWidget(self.library_page)
        self.stack.addWidget(self.detail_page)
        self.stack.addWidget(self.tasks_page)
        if self.records_page is not None:
            self.stack.addWidget(self.records_page)
        layout.addWidget(self.stack, stretch=1)

        self.library_page.book_selected.connect(self._open_detail)
        self.library_page.batch_requested.connect(self._on_batch)
        self.detail_page.back_requested.connect(self._back_to_library)
        self.detail_page.edit_requested.connect(self._on_edit_detail)

        if self._scheduler is not None:
            self._scheduler.register("batch-metadata", self._batch_handler)

        self.nav.setCurrentRow(0)

    # ---- 导航 / 切换 ----

    def _on_nav_changed(self, row: int) -> None:
        item = self.nav.item(row)
        if item is None:
            return
        index = int(item.data(Qt.UserRole))
        self.stack.setCurrentIndex(index)
        if index == _PAGE_RECORDS and self.records_page is not None:
            self.records_page.refresh()

    def _open_detail(self, book_id: str) -> None:
        detail = self._library_reader.get_detail(book_id)
        self._current_detail = detail
        self.detail_page.load_detail(detail)
        self.stack.setCurrentIndex(_PAGE_DETAIL)

    def _back_to_library(self) -> None:
        self.stack.setCurrentIndex(_PAGE_LIBRARY)
        self.library_page.refresh()

    # ---- 编辑 / 批量 / 记录（批次 B5）----

    def _on_edit_detail(self) -> None:
        if self._writer is None or self._current_detail is None:
            return
        dialog = EditBookDialog(self._writer, self._current_detail, self)
        if dialog.exec():
            self._open_detail(self._current_detail.base.book_id)
            self.library_page.refresh()
            if self.records_page is not None:
                self.records_page.refresh()

    def _on_batch(self, book_ids: list[str]) -> None:
        if self._writer is None:
            return
        dialog = BatchEditDialog(self._writer, book_ids, self)
        if not dialog.exec():
            return
        op_type, draft, ids, scope = dialog.result_values()
        self._submit_batch(op_type, draft, ids, scope)

    def _submit_batch(self, op_type: str, draft: dict, book_ids: list[str], scope: dict | None = None) -> None:
        if self._scheduler is None or self._repo is None:
            QMessageBox.information(self, "任务中心未就绪", "批量整理需要任务中心支持。")
            return
        # 参数（含待改取值 draft、有效写回范围与各条目并发快照）持久化进任务记录，
        # handler 可自包含执行 / 恢复；恢复时读原始 params，不重新生成预览或快照。
        self._scheduler.submit(
            task_type="batch-metadata",
            name=f"批量整理 · {op_type}",
            params={"ids": book_ids, "op": op_type, "draft": draft, "scope": scope or {}},
        )

    def _batch_handler(self, task, entry) -> dict:
        import json

        params = json.loads(task.params_json)
        op_type = params.get("op", "")
        draft = params.get("draft") or {}
        book_ids = params.get("ids") or []
        total = len(book_ids)
        self._repo.update_progress(task.task_id, stage="批量整理", done=0, total=total)

        def on_progress(done: int, count: int) -> None:
            self._repo.update_progress(task.task_id, done=done, total=count)

        # 新白名单以参数键 ``scope`` 为准。历史参数格式（旧 ``snapshots`` 键或
        # 完全无范围键）不构成本批可执行范围：不得把旧快照当成新的 CHANGE_OK
        # 白名单自动扩大范围，整批拒绝、不调用写回入口。
        if "scope" not in params:
            results = [
                {
                    "book_id": book_id,
                    "ok": False,
                    "outcome": "denied",
                    "reason": "历史任务缺少已确认预览范围白名单，拒绝执行",
                    "changed": False,
                }
                for book_id in book_ids
            ]
        else:
            scope = params.get("scope") or {}
            results = self._writer.apply_batch(
                book_ids, draft, op_type, task_id=task.task_id,
                on_progress=on_progress, scope=scope,
            )
        ok = sum(1 for r in results if r["ok"])
        changed = sum(1 for r in results if r["changed"])
        return {
            "summary": f"成功 {ok}/{total}，实际变更 {changed}",
            "results": results,
        }

    # ---- 对外便于测试 ----

    def page_index(self) -> int:
        return self.stack.currentIndex()

    def refresh_current(self) -> None:
        widget = self.stack.currentWidget()
        refresh = getattr(widget, "refresh", None)
        if callable(refresh):
            refresh()
