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
    QStackedWidget,
    QWidget,
)

from ..library.reader import LibraryReader
from ..library.tasks_reader import TaskReader
from .pages import DetailPage, LibraryPage, TasksPage

# 栈内页面索引。
_PAGE_LIBRARY = 0
_PAGE_DETAIL = 1
_PAGE_TASKS = 2

# 导航项 -> 栈索引。
_NAV_ITEMS = (
    ("资料", _PAGE_LIBRARY),
    ("任务中心", _PAGE_TASKS),
)


class MainWindow(QMainWindow):
    """NCM 2.0 批次 A 主窗口。"""

    def __init__(
        self,
        library_reader: LibraryReader,
        task_reader: TaskReader,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("NCM2")
        self.resize(1080, 720)

        self._library_reader = library_reader
        self._task_reader = task_reader

        central = QWidget()
        self.setCentralWidget(central)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.nav = QListWidget()
        self.nav.setObjectName("NavPanel")
        self.nav.setFixedWidth(176)
        self.nav.setFocusPolicy(Qt.NoFocus)
        for label, index in _NAV_ITEMS:
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, index)
            self.nav.addItem(item)
        self.nav.currentRowChanged.connect(self._on_nav_changed)
        layout.addWidget(self.nav)

        self.stack = QStackedWidget()
        self.library_page = LibraryPage(library_reader)
        self.detail_page = DetailPage()
        self.tasks_page = TasksPage(task_reader)
        self.stack.addWidget(self.library_page)
        self.stack.addWidget(self.detail_page)
        self.stack.addWidget(self.tasks_page)
        layout.addWidget(self.stack, stretch=1)

        self.library_page.book_selected.connect(self._open_detail)
        self.detail_page.back_requested.connect(self._back_to_library)

        self.nav.setCurrentRow(0)

    # ---- 导航 / 切换 ----

    def _on_nav_changed(self, row: int) -> None:
        item = self.nav.item(row)
        if item is None:
            return
        self.stack.setCurrentIndex(int(item.data(Qt.UserRole)))

    def _open_detail(self, book_id: str) -> None:
        detail = self._library_reader.get_detail(book_id)
        self.detail_page.load_detail(detail)
        self.stack.setCurrentIndex(_PAGE_DETAIL)

    def _back_to_library(self) -> None:
        self.stack.setCurrentIndex(_PAGE_LIBRARY)
        self.library_page.refresh()

    # ---- 对外便于测试 ----

    def page_index(self) -> int:
        return self.stack.currentIndex()

    def refresh_current(self) -> None:
        widget = self.stack.currentWidget()
        refresh = getattr(widget, "refresh", None)
        if callable(refresh):
            refresh()
