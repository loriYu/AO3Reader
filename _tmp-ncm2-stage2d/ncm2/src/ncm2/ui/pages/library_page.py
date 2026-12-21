"""资料列表页（批次 A3 只读浏览；批次 B5 增加勾选与编辑 / 批量整理入口）。

搜索、条件筛选、排序、列表模式切换与基本统计来自 ``LibraryReader``；
页面不直连数据库，写回 / 批量操作经信号上交主窗口，由 writer 编排并走统一执行入口。
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...library.models import COMPLETION_VALUES, RATING_LABELS, RATING_VALUES
from ...library.reader import (
    SORT_AUTHOR,
    SORT_CREATED,
    SORT_RATING,
    SORT_TITLE,
    SORT_UPDATED,
    BookQuery,
    LibraryReader,
)
from ...security import Action, Category, Scope
from ..presentation import (
    ENTRY_UNAVAILABLE,
    is_entry_enabled,
    is_entry_visible,
)

# 列表行内携带 book_id 的角色。
_ROLE_BOOK_ID = Qt.UserRole + 1


def _apply_entry(button: QPushButton, state: str) -> None:
    """按准入呈现态设置按钮可见 / 可用；闸门未装配保持现状（挂账①）。"""
    if state == ENTRY_UNAVAILABLE:
        return
    button.setVisible(is_entry_visible(state))
    button.setEnabled(is_entry_enabled(state))

_SORT_OPTIONS = (
    (SORT_TITLE, "标题"),
    (SORT_AUTHOR, "作者"),
    (SORT_UPDATED, "更新时间"),
    (SORT_CREATED, "创建时间"),
    (SORT_RATING, "星级"),
)

_MODE_STANDARD = "标准"
_MODE_COMPACT = "紧凑"


class LibraryPage(QWidget):
    """资料列表页；点击条目时通过 ``book_selected`` 把 book_id 交给主窗口。"""

    book_selected = Signal(str)
    batch_requested = Signal(list)

    def __init__(
        self,
        reader: LibraryReader,
        parent: QWidget | None = None,
        presentation: object | None = None,
    ) -> None:
        super().__init__(parent)
        self._reader = reader
        self._pres = presentation
        self._books: list = []
        self._build_ui()
        self._apply_search_echo()
        self.refresh()

    def refresh_presentation(self) -> None:
        """隐私模式 / 准入结论变化后由主窗口触发刷新（D6-D）。"""
        self._apply_search_echo()
        self.refresh()

    def _apply_search_echo(self) -> None:
        """隐私开启用密码回显隐藏搜索框明文；不改搜索文本与查询条件。"""
        privacy = self._pres is not None and self._pres.privacy_enabled
        self.search_edit.setEchoMode(
            QLineEdit.Password if privacy else QLineEdit.Normal
        )

    # ---- 界面搭建 ----

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        title = QLabel("资料")
        title.setObjectName("Title")
        root.addWidget(title)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("按名称 / 作者 / 系列 / 简介筛选")
        self.search_edit.textChanged.connect(self.refresh)
        bar.addWidget(self.search_edit, stretch=3)

        self.completion_combo = QComboBox()
        self.completion_combo.addItem("完结：全部", None)
        for value in COMPLETION_VALUES:
            self.completion_combo.addItem(value, value)
        self.completion_combo.currentIndexChanged.connect(self.refresh)
        bar.addWidget(self.completion_combo)

        self.rating_combo = QComboBox()
        self.rating_combo.addItem("星级：全部", None)
        for value in RATING_VALUES:
            self.rating_combo.addItem(f"星级：{RATING_LABELS[value]}", value)
        self.rating_combo.currentIndexChanged.connect(self.refresh)
        bar.addWidget(self.rating_combo)

        self.platform_combo = QComboBox()
        self.platform_combo.addItem("来源：全部", None)
        self.platform_combo.currentIndexChanged.connect(self.refresh)
        bar.addWidget(self.platform_combo)

        self.sort_combo = QComboBox()
        for key, label in _SORT_OPTIONS:
            self.sort_combo.addItem(label, key)
        self.sort_combo.currentIndexChanged.connect(self.refresh)
        bar.addWidget(self.sort_combo)

        self.dir_combo = QComboBox()
        self.dir_combo.addItem("升序", False)
        self.dir_combo.addItem("降序", True)
        self.dir_combo.currentIndexChanged.connect(self.refresh)
        bar.addWidget(self.dir_combo)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem(_MODE_STANDARD)
        self.mode_combo.addItem(_MODE_COMPACT)
        self.mode_combo.currentIndexChanged.connect(self.refresh)
        bar.addWidget(self.mode_combo)

        root.addLayout(bar)

        action_bar = QHBoxLayout()
        self.edit_btn = QPushButton("编辑选中")
        self.edit_btn.clicked.connect(self._on_edit_selected)
        self.batch_btn = QPushButton("批量整理")
        self.batch_btn.clicked.connect(self._on_batch)
        action_bar.addWidget(self.edit_btn)
        action_bar.addWidget(self.batch_btn)
        action_bar.addStretch(1)
        root.addLayout(action_bar)

        self.stat_label = QLabel("")
        self.stat_label.setObjectName("Stat")
        root.addWidget(self.stat_label)

        self.list_widget = QListWidget()
        self.list_widget.itemClicked.connect(self._on_item_clicked)
        root.addWidget(self.list_widget, stretch=1)

    # ---- 数据刷新 ----

    def refresh(self) -> None:
        """按当前控件条件重新查询；读取失败时展示空状态，不抛到界面外。"""
        self._reload_platforms()
        try:
            query = self._build_query()
            self._books = self._reader.search(query)
            stats = self._reader.statistics()
        except Exception as exc:  # noqa: BLE001 - 界面层兜底，避免异常直接崩溃
            self._books = []
            self.list_widget.clear()
            if self._pres is not None and self._pres.privacy_enabled:
                self.stat_label.setText(self._pres.error_text(str(exc)))
            else:
                self.stat_label.setText(f"读取资料失败：{exc}")
            return

        self._render(stats.total)

    def _reload_platforms(self) -> None:
        # 平台下拉由当前库内取值；刷新时保留已选平台。
        try:
            platforms = self._reader.platforms()
        except Exception:  # noqa: BLE001
            platforms = []
        current = self.platform_combo.currentData()
        self.platform_combo.blockSignals(True)
        self.platform_combo.clear()
        self.platform_combo.addItem("来源：全部", None)
        privacy = self._pres is not None and self._pres.privacy_enabled
        for p in platforms:
            label = self._pres.platform(p) if privacy else p
            # itemData 恒为真实平台值，脱敏只改显示文本，不改筛选条件。
            self.platform_combo.addItem(label, p)
        if current:
            for i in range(self.platform_combo.count()):
                if self.platform_combo.itemData(i) == current:
                    self.platform_combo.setCurrentIndex(i)
                    break
        self.platform_combo.blockSignals(False)

    def _build_query(self) -> BookQuery:
        return BookQuery(
            keyword=self.search_edit.text(),
            completion=self.completion_combo.currentData(),
            rating=self.rating_combo.currentData(),
            source_platform=self.platform_combo.currentData(),
            sort_key=self.sort_combo.currentData(),
            sort_desc=bool(self.dir_combo.currentData()),
        )

    def _render(self, total: int) -> None:
        self.list_widget.clear()
        compact = self.mode_combo.currentText() == _MODE_COMPACT
        for book in self._books:
            item = QListWidgetItem()
            item.setData(_ROLE_BOOK_ID, book.book_id)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            if compact:
                item.setText(self._compact_line(book))
            else:
                item.setText(self._standard_title(book))
                item.setToolTip(self._compact_line(book))
            self.list_widget.addItem(item)
        if self._pres is not None:
            self.stat_label.setText(self._pres.stat_line(len(self._books), total))
        else:
            self.stat_label.setText(
                f"共 {len(self._books)} 条"
                + (f"（库内 {total} 条）" if total != len(self._books) else "")
            )
        self._apply_entry_states()

    # ---- 准入入口接线（D6-D）----

    def _apply_entry_states(self) -> None:
        if self._pres is None:
            return
        single = self._pres.entry_state(
            action=Action.METADATA_WRITE, category=Category.LOCAL, scope=Scope.SINGLE,
        )
        batch = self._pres.entry_state(
            action=Action.METADATA_WRITE, category=Category.LOCAL, scope=Scope.SELECTED,
        )
        _apply_entry(self.edit_btn, single)
        _apply_entry(self.batch_btn, batch)

    # ---- 行文案 ----

    def _standard_title(self, book) -> str:
        if self._pres is not None:
            title = self._pres.title(book.title) or "（未命名）"
            author = self._pres.author(book.author) or "作者待补"
            return f"{title}　·　{author}"
        title = book.title or "（未命名）"
        author = book.author or "作者待补"
        return f"{title}　·　{author}"

    def _compact_line(self, book) -> str:
        if self._pres is not None:
            title = self._pres.title(book.title) or "（未命名）"
            author = self._pres.author(book.author) or "作者待补"
            series = self._pres.series(book.series)
            platform = self._pres.platform(book.source_platform)
            parts = [p for p in (author, series, platform) if p]
            return f"{title}　—　" + " · ".join(parts)
        parts = [p for p in (book.author or "作者待补", book.series, book.source_platform,
                              book.completion, RATING_LABELS.get(book.rating, "")) if p]
        return f"{book.title or '（未命名）'}　—　" + " · ".join(parts)

    # ---- 交互 ----

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        book_id = item.data(_ROLE_BOOK_ID)
        if book_id:
            self.book_selected.emit(book_id)

    def _checked_ids(self) -> list[str]:
        ids: list[str] = []
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            if item.checkState() == Qt.Checked:
                book_id = item.data(_ROLE_BOOK_ID)
                if book_id:
                    ids.append(book_id)
        return ids

    def _on_edit_selected(self) -> None:
        ids = self._checked_ids()
        if not ids:
            current = self.list_widget.currentItem()
            if current is not None:
                book_id = current.data(_ROLE_BOOK_ID)
                if book_id:
                    self.book_selected.emit(book_id)
            return
        # 单条编辑走详情页；多条勾选时只取第一条进入详情，批量走批量整理。
        self.book_selected.emit(ids[0])

    def _on_batch(self) -> None:
        ids = self._checked_ids()
        if not ids:
            return
        self.batch_requested.emit(ids)

    def select_first(self) -> None:
        """无参进入时可由主窗口调用；批次 A 预留。"""
        if self.list_widget.count():
            self.list_widget.setCurrentRow(0)
