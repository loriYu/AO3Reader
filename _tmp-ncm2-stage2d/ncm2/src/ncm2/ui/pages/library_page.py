"""资料列表页（D8-2：真实数据驱动的表格 / 筛选 / 排序 / 分页 / 列管理）。

搜索、条件筛选、排序、分页与统计来自 ``LibraryReader``；页面不直连数据库，
写回 / 批量操作经信号上交主窗口，由 writer 编排并走统一执行入口。

本页只做只读浏览与筛选展示，不新增批量修改 / 删除 / 覆盖入口；既有编辑 / 批量
整理按钮沿用 D6-D 准入门禁呈现。
"""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...library.models import (
    COMPLETION_VALUES,
    LIBRARY_COLUMNS,
    RATING_LABELS,
    RATING_VALUES,
)
from ...library.reader import (
    SORT_AUTHOR,
    SORT_CHAPTERS,
    SORT_CHARS,
    SORT_COMPLETION,
    SORT_CREATED,
    SORT_RATING,
    SORT_SEQ,
    SORT_SIZE,
    SORT_TITLE,
    BookQuery,
    LibraryReader,
)
from ...library.range_filter import parse_range
from ...security import Action, Category, Scope
from ...core.ui_state import UiStateStore
from ..presentation import (
    ENTRY_UNAVAILABLE,
    is_entry_enabled,
    is_entry_visible,
)

# 列表行内携带 book_id 的角色。
_ROLE_BOOK_ID = Qt.UserRole + 1

# 列内部键与表头顺序（对齐 models.LIBRARY_COLUMNS，避免两处漂移）。
_COLUMN_KEYS: tuple[str, ...] = tuple(c["key"] for c in LIBRARY_COLUMNS)
_COLUMN_LABELS: dict[str, str] = {c["key"]: c["label"] for c in LIBRARY_COLUMNS}

_SORT_OPTIONS = (
    (SORT_TITLE, "名称"),
    (SORT_AUTHOR, "来源"),
    (SORT_COMPLETION, "完成状态"),
    (SORT_CHARS, "字符数"),
    (SORT_SIZE, "文件大小"),
    (SORT_SEQ, "版本"),
    (SORT_CHAPTERS, "条目数"),
    (SORT_CREATED, "导入日期"),
    (SORT_RATING, "星级"),
)

_SYNC_OPTIONS = (
    ("全部", None),
    ("未知", "未知"),
    ("已关联", "已关联"),
    ("mismatch", "mismatch"),
    ("missing", "missing"),
    ("read_failed", "read_failed"),
    ("failed", "failed"),
)

_CLEANED_OPTIONS = (("全部", None), ("已清理", True), ("未清理", False))


def _apply_entry(button: QPushButton, state: str) -> None:
    """按准入呈现态设置按钮可见 / 可用；闸门未装配保持现状（挂账①）。"""
    if state == ENTRY_UNAVAILABLE:
        return
    button.setVisible(is_entry_visible(state))
    button.setEnabled(is_entry_enabled(state))


def _fmt_size(size: int) -> str:
    if size <= 0:
        return "—"
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.2f} MB"


def _fmt_time(value: Any) -> str:
    if value is None:
        return "—"
    try:
        return value.strftime("%Y-%m-%d %H:%M")
    except (AttributeError, ValueError):
        return str(value)


class LibraryPage(QWidget):
    """资料列表页；点击条目时通过 ``book_selected`` 把 book_id 交给主窗口。"""

    book_selected = Signal(str)
    batch_requested = Signal(list)
    ad_clean_requested = Signal(str)

    def __init__(
        self,
        reader: LibraryReader,
        parent: QWidget | None = None,
        presentation: object | None = None,
        state_store: UiStateStore | None = None,
    ) -> None:
        super().__init__(parent)
        self._reader = reader
        self._pres = presentation
        self._state_store = state_store
        self._books: list = []
        self._total: int = 0
        self._page: int = 0
        self._page_size: int = 20
        self._suppress_persist: bool = False
        self._invalid_ranges: list[str] = []
        self._build_ui()
        self._restore_column_layout()
        self._apply_search_echo()
        self.refresh()

    # ---- 准入 / 脱敏 ----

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

    def _build_range_edit(self, placeholder: str) -> QLineEdit:
        edit = QLineEdit()
        edit.setPlaceholderText(placeholder)
        edit.setMaximumWidth(130)
        edit.textChanged.connect(self._on_filter_changed)
        return edit

    # ---- 界面搭建 ----

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        title = QLabel("资料")
        title.setObjectName("Title")
        root.addWidget(title)

        # 统计概览条：真实来自 LibraryReader.statistics()，可点击进入对应筛选列表。
        self._stat_layout = QHBoxLayout()
        self._stat_layout.setSpacing(8)
        self._stat_chips: list[QPushButton] = []
        root.addLayout(self._stat_layout)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("按名称 / 作者 / 系列 / 简介筛选")
        self.search_edit.textChanged.connect(self._on_filter_changed)
        bar.addWidget(self.search_edit, stretch=3)

        self.completion_combo = QComboBox()
        self.completion_combo.addItem("完结：全部", None)
        for value in COMPLETION_VALUES:
            self.completion_combo.addItem(value, value)
        self.completion_combo.currentIndexChanged.connect(self._on_filter_changed)
        bar.addWidget(self.completion_combo)

        self.rating_combo = QComboBox()
        self.rating_combo.addItem("星级：全部", None)
        for value in RATING_VALUES:
            self.rating_combo.addItem(f"星级：{RATING_LABELS[value]}", value)
        self.rating_combo.currentIndexChanged.connect(self._on_filter_changed)
        bar.addWidget(self.rating_combo)

        self.platform_combo = QComboBox()
        self.platform_combo.addItem("来源：全部", None)
        self.platform_combo.currentIndexChanged.connect(self._on_filter_changed)
        bar.addWidget(self.platform_combo)

        self.tag_edit = QLineEdit()
        self.tag_edit.setPlaceholderText("分类包含…")
        self.tag_edit.setMaximumWidth(120)
        self.tag_edit.textChanged.connect(self._on_filter_changed)
        bar.addWidget(self.tag_edit)

        self.format_edit = QLineEdit()
        self.format_edit.setPlaceholderText("格式…")
        self.format_edit.setMaximumWidth(90)
        self.format_edit.textChanged.connect(self._on_filter_changed)
        bar.addWidget(self.format_edit)

        self.status_combo = QComboBox()
        for label, value in _SYNC_OPTIONS:
            self.status_combo.addItem(label, value)
        self.status_combo.currentIndexChanged.connect(self._on_filter_changed)
        bar.addWidget(self.status_combo)

        self.cleaned_combo = QComboBox()
        for label, value in _CLEANED_OPTIONS:
            self.cleaned_combo.addItem(label, value)
        self.cleaned_combo.currentIndexChanged.connect(self._on_filter_changed)
        bar.addWidget(self.cleaned_combo)

        self.sort_combo = QComboBox()
        for key, label in _SORT_OPTIONS:
            self.sort_combo.addItem(label, key)
        self.sort_combo.currentIndexChanged.connect(self._on_filter_changed)
        bar.addWidget(self.sort_combo)

        self.dir_combo = QComboBox()
        self.dir_combo.addItem("升序", False)
        self.dir_combo.addItem("降序", True)
        self.dir_combo.currentIndexChanged.connect(self._on_filter_changed)
        bar.addWidget(self.dir_combo)

        root.addLayout(bar)

        # 数值列区间筛选（对齐 NCM1 列区间口径）：单值 / 闭区间 / >= / <= / > / <。
        # 仅文件大小接受 KB/MB/GB 单位；解析失败的条件不套用，fail-closed 不伪造结果。
        range_bar = QHBoxLayout()
        range_bar.setSpacing(8)
        range_bar.addWidget(QLabel("区间"))
        self.chars_edit = self._build_range_edit("字数 1000-5000")
        self.size_edit = self._build_range_edit("大小 >=1.5MB")
        self.chapters_edit = self._build_range_edit("章节 >=10")
        self.seq_edit = self._build_range_edit("版本 >=2")
        range_bar.addWidget(self.chars_edit)
        range_bar.addWidget(self.size_edit)
        range_bar.addWidget(self.chapters_edit)
        range_bar.addWidget(self.seq_edit)
        range_bar.addStretch(1)
        root.addLayout(range_bar)

        action_bar = QHBoxLayout()
        self.edit_btn = QPushButton("编辑选中")
        self.edit_btn.clicked.connect(self._on_edit_selected)
        self.batch_btn = QPushButton("批量整理")
        self.batch_btn.clicked.connect(self._on_batch)
        self.ad_clean_btn = QPushButton("广告清洗选中")
        self.ad_clean_btn.clicked.connect(self._on_ad_clean)
        action_bar.addWidget(self.edit_btn)
        action_bar.addWidget(self.batch_btn)
        action_bar.addWidget(self.ad_clean_btn)
        action_bar.addStretch(1)

        self.prev_btn = QPushButton("上一页")
        self.prev_btn.clicked.connect(self._on_prev_page)
        self.next_btn = QPushButton("下一页")
        self.next_btn.clicked.connect(self._on_next_page)
        self.page_label = QLabel("")
        action_bar.addStretch(1)
        action_bar.addWidget(self.prev_btn)
        action_bar.addWidget(self.page_label)
        action_bar.addWidget(self.next_btn)
        root.addLayout(action_bar)

        self.stat_label = QLabel("")
        self.stat_label.setObjectName("Stat")
        root.addWidget(self.stat_label)

        self.table = QTableWidget(0, len(_COLUMN_KEYS))
        self.table.setHorizontalHeaderLabels([_COLUMN_LABELS[k] for k in _COLUMN_KEYS])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(False)
        header = self.table.horizontalHeader()
        header.setSectionsMovable(True)
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(True)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_column_menu)
        header.sectionMoved.connect(self._persist_column_layout)
        header.sectionResized.connect(self._persist_column_layout)
        self.table.itemClicked.connect(self._on_item_clicked)
        root.addWidget(self.table, stretch=1)

    # ---- 列布局持久化 ----

    def _persist_column_layout(self, *_: Any) -> None:
        if self._state_store is None or self._suppress_persist:
            return
        header = self.table.horizontalHeader()
        order: list[str] = []
        hidden: list[str] = []
        widths: dict[str, int] = {}
        for visual in range(self.table.columnCount()):
            logical = header.logicalIndex(visual)
            key = _COLUMN_KEYS[logical]
            order.append(key)
            if header.isSectionHidden(logical):
                hidden.append(key)
            widths[key] = self.table.columnWidth(logical)
        self._state_store.set(
            "library_columns",
            {"order": order, "hidden": hidden, "widths": widths},
        )

    def _restore_column_layout(self) -> None:
        if self._state_store is None:
            return
        saved = self._state_store.get("library_columns") or {}
        hidden = saved.get("hidden") or []
        widths = saved.get("widths") or {}
        saved_order = saved.get("order") or []
        self._suppress_persist = True
        try:
            for logical, key in enumerate(_COLUMN_KEYS):
                self.table.setColumnHidden(logical, key in hidden)
                if key in widths and int(widths[key]) > 0:
                    self.table.setColumnWidth(logical, int(widths[key]))
            if saved_order and len(saved_order) == len(_COLUMN_KEYS):
                for visual, key in enumerate(saved_order):
                    logical = _COLUMN_KEYS.index(key)
                    self.table.horizontalHeader().moveSection(
                        self.table.horizontalHeader().visualIndex(logical), visual
                    )
        finally:
            self._suppress_persist = False

    def _show_column_menu(self, pos: Any) -> None:
        menu = QMenu(self)
        for logical, key in enumerate(_COLUMN_KEYS):
            label = _COLUMN_LABELS[key]
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(not self.table.isColumnHidden(logical))
            action.triggered.connect(
                lambda checked, l=logical: self._toggle_column(l, checked)
            )
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _toggle_column(self, logical: int, checked: bool) -> None:
        self.table.setColumnHidden(logical, not checked)
        self._persist_column_layout()

    # ---- 筛选 / 分页 ----

    def _on_filter_changed(self) -> None:
        self._page = 0
        self.refresh()

    def _on_prev_page(self) -> None:
        if self._page > 0:
            self._page -= 1
            self.refresh()

    def _on_next_page(self) -> None:
        if (self._page + 1) * self._page_size < self._total:
            self._page += 1
            self.refresh()

    def apply_filters(self, filters: dict[str, Any]) -> None:
        """外部页面穿透：按给定条件应用筛选并刷新（保留当前查询条件）。"""
        self._suppress_persist = True
        try:
            if "keyword" in filters:
                self.search_edit.setText(str(filters["keyword"] or ""))
            if "completion" in filters:
                self._select_by_data(self.completion_combo, filters["completion"])
            if "rating" in filters:
                self._select_by_data(self.rating_combo, filters["rating"])
            if "source_platform" in filters:
                self._select_by_data(self.platform_combo, filters["source_platform"])
            if "tag" in filters:
                self.tag_edit.setText(str(filters["tag"] or ""))
            if "file_format" in filters:
                self.format_edit.setText(str(filters["file_format"] or ""))
            if "sync_status" in filters:
                self._select_by_data(self.status_combo, filters["sync_status"])
            if "body_cleaned" in filters:
                self._select_by_data(self.cleaned_combo, filters["body_cleaned"])
            if "sort_key" in filters:
                self._select_by_data(self.sort_combo, filters["sort_key"])
            if "sort_desc" in filters:
                self._select_by_data(self.dir_combo, bool(filters["sort_desc"]))
        finally:
            self._suppress_persist = False
        self._page = 0
        self.refresh()

    @staticmethod
    def _select_by_data(combo: QComboBox, value: Any) -> None:
        if value is None:
            combo.setCurrentIndex(0)
            return
        for i in range(combo.count()):
            if combo.itemData(i) == value:
                combo.setCurrentIndex(i)
                return

    # ---- 数据刷新 ----

    def refresh(self) -> None:
        """按当前控件条件重新查询；读取失败时展示空状态，不抛到界面外。"""
        self._refresh_stat_strip()
        self._reload_platforms()
        try:
            query = self._build_query()
            self._total, self._books = self._reader.list_page(query)
        except Exception as exc:  # noqa: BLE001 - 界面层兜底，避免异常直接崩溃
            self._books = []
            self._total = 0
            self.table.setRowCount(0)
            if self._pres is not None and self._pres.privacy_enabled:
                self.stat_label.setText(self._pres.error_text(str(exc)))
            else:
                self.stat_label.setText(f"读取资料失败：{exc}")
            return
        self._render()

    def _refresh_stat_strip(self) -> None:
        """刷新顶部统计概览条；统计值全部来自真实查询，点击套用对应筛选。"""
        while self._stat_layout.count():
            item = self._stat_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._stat_chips = []
        try:
            stats = self._reader.statistics()
        except Exception:  # noqa: BLE001 - 统计失败不影响列表读取，单独兜底
            tip = QLabel("统计读取失败")
            self._stat_layout.addWidget(tip)
            return

        privacy = self._pres is not None and self._pres.privacy_enabled

        def add_chip(label: str, count: int, filters: dict[str, Any]) -> None:
            text = f"{label}  {count}" if not privacy else label
            button = QPushButton(text)
            button.clicked.connect(lambda _=False, f=filters: self.apply_filters(f))
            self._stat_layout.addWidget(button)
            self._stat_chips.append(button)

        add_chip("全部", stats.total, {})
        for comp in COMPLETION_VALUES:
            n = stats.by_completion.get(comp, 0)
            if n:
                add_chip(comp, n, {"completion": comp})
        for rating in RATING_VALUES:
            n = stats.by_rating.get(rating, 0)
            if n:
                add_chip(RATING_LABELS[rating], n, {"rating": rating})
        for platform, n in stats.by_platform.items():
            label = self._pres.platform(platform) if self._pres else platform
            add_chip(label, n, {"source_platform": platform})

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

    def _range_bounds(
        self, edit: QLineEdit, *, size_unit: bool, label: str, strip_prefix: bool = False
    ) -> tuple[Optional[int], Optional[int]]:
        """解析单个区间输入；不可识别时登记到 ``_invalid_ranges`` 并返回不限制。"""
        raw = edit.text()
        if strip_prefix:
            # 对齐 NCM1 版本列输入：允许带 v/V 前缀，解析前剥离。
            raw = raw.replace("v", "").replace("V", "")
        low, high = parse_range(raw, size_unit=size_unit)
        if edit.text().strip() and low is None and high is None:
            self._invalid_ranges.append(label)
        return low, high

    def _build_query(self) -> BookQuery:
        self._invalid_ranges = []
        chars_min, chars_max = self._range_bounds(self.chars_edit, size_unit=False, label="字数")
        size_min, size_max = self._range_bounds(self.size_edit, size_unit=True, label="大小")
        chapters_min, chapters_max = self._range_bounds(self.chapters_edit, size_unit=False, label="章节")
        seq_min, seq_max = self._range_bounds(self.seq_edit, size_unit=False, label="版本", strip_prefix=True)
        return BookQuery(
            keyword=self.search_edit.text(),
            completion=self.completion_combo.currentData(),
            rating=self.rating_combo.currentData(),
            source_platform=self.platform_combo.currentData(),
            tag=self.tag_edit.text().strip() or None,
            file_format=self.format_edit.text().strip() or None,
            sync_status=self.status_combo.currentData(),
            body_cleaned=self.cleaned_combo.currentData(),
            chars_min=chars_min,
            chars_max=chars_max,
            size_min=size_min,
            size_max=size_max,
            chapters_min=chapters_min,
            chapters_max=chapters_max,
            seq_min=seq_min,
            seq_max=seq_max,
            sort_key=self.sort_combo.currentData(),
            sort_desc=bool(self.dir_combo.currentData()),
            limit=self._page_size,
            offset=self._page * self._page_size,
        )

    # ---- 渲染 ----

    def _row_values(self, book: Any) -> dict[str, str]:
        if self._pres is not None:
            title = self._pres.title(book.title) or "（未命名）"
            author = self._pres.author(book.author) or "作者待补"
            platform = self._pres.platform(book.source_platform)
        else:
            title = book.title or "（未命名）"
            author = book.author or "作者待补"
            platform = book.source_platform or ""
        return {
            "title": title,
            "author": author,
            "completion": book.completion or "未知",
            "tag": book.tag_text or "—",
            "chars": str(book.chars) if book.chars else "0",
            "size": _fmt_size(book.size),
            "seq": str(book.seq),
            "chapters": str(book.chapters) if book.chapters else "0",
            "sync_status": book.sync_status or "未知",
            "created_at": _fmt_time(book.created_at),
            "file_format": book.file_format or "—",
            "rating": RATING_LABELS.get(book.rating, "未评"),
            "body_cleaned": "是" if book.body_cleaned else "否",
            "platform": platform,
        }

    def _render(self) -> None:
        self.table.setRowCount(0)
        for book in self._books:
            row = self.table.rowCount()
            self.table.insertRow(row)
            values = self._row_values(book)
            for logical, key in enumerate(_COLUMN_KEYS):
                item = QTableWidgetItem(values.get(key, "—"))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                item.setData(_ROLE_BOOK_ID, book.book_id)
                if logical == 0:
                    # 首列作为批量勾选列：可勾选、默认未勾选；多选结果走既有批量写回链路。
                    item.setCheckState(Qt.Unchecked)
                    tooltip = " · ".join(
                        part for part in (values["title"], values["author"], values["platform"]) if part
                    )
                    item.setToolTip(tooltip)
                self.table.setItem(row, logical, item)
        total_pages = max(1, (self._total + self._page_size - 1) // self._page_size)
        self.page_label.setText(f"第 {self._page + 1} / {total_pages} 页")
        self.prev_btn.setEnabled(self._page > 0)
        self.next_btn.setEnabled((self._page + 1) * self._page_size < self._total)
        if self._pres is not None:
            self.stat_label.setText(self._pres.stat_line(len(self._books), self._total))
        else:
            self.stat_label.setText(
                f"共 {self._total} 条，本页 {len(self._books)} 条"
            )
        if self._invalid_ranges:
            self.stat_label.setText(
                self.stat_label.text() + "；区间格式未识别：" + "、".join(self._invalid_ranges)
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

    # ---- 交互 ----

    def _selected_row_id(self) -> Optional[str]:
        item = self.table.currentItem()
        return item.data(_ROLE_BOOK_ID) if item is not None else None

    def _checked_ids(self) -> list[str]:
        # 表格以单选为主；勾选状态沿用首列记录，批量整理入口保留既有信号。
        ids: list[str] = []
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None and item.checkState() == Qt.Checked:
                book_id = item.data(_ROLE_BOOK_ID)
                if book_id:
                    ids.append(book_id)
        return ids

    def _on_item_clicked(self, item: QTableWidgetItem) -> None:
        if item is None:
            return
        # 首列是批量勾选列：点击只改变勾选状态，不打开详情、不触发 book_selected；
        # 其余内容列点击仍按既有行为把 book_id 交给主窗口打开详情。
        if self.table.column(item) == 0:
            return
        book_id = item.data(_ROLE_BOOK_ID)
        if book_id:
            self.book_selected.emit(book_id)

    def _on_edit_selected(self) -> None:
        book_id = self._selected_row_id()
        if book_id:
            self.book_selected.emit(book_id)

    def _on_batch(self) -> None:
        ids = self._checked_ids()
        if not ids:
            current = self._selected_row_id()
            if current:
                ids = [current]
        if not ids:
            return
        self.batch_requested.emit(ids)

    def _on_ad_clean(self) -> None:
        book_id = self._selected_row_id()
        if book_id:
            self.ad_clean_requested.emit(book_id)

    def select_first(self) -> None:
        """无参进入时可由主窗口调用；批次 A 预留。"""
        if self.table.rowCount():
            self.table.setCurrentCell(0, 0)
