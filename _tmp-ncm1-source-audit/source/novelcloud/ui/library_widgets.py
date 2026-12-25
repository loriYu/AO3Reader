"""书库专用控件：分组表格、可拖拽工具栏、更多操作抽屉。

这里只负责显示与交互，不直接改数据库。工具栏顺序/显隐存 config.json。
"""
from __future__ import annotations

from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QModelIndex,
    QMimeData,
    QObject,
    QPoint,
    QRect,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor, QDrag, QFont, QFontMetrics, QPainter, QPen, QPolygon,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from . import theme

ACTION_MIME = "application/x-ncm-library-action"


class _PageSignals(QObject):
    ready = Signal(int, int, object)
    failed = Signal(int, int)


class _PageLoader(QRunnable):
    """在后台线程取一页；UI 只等信号，不再被 OFFSET 深翻页冻住。"""

    def __init__(self, loader, start: int, size: int, generation: int):
        super().__init__()
        self.loader = loader
        self.start = start
        self.size = size
        self.generation = generation
        self.signals = _PageSignals()

    def run(self) -> None:
        try:
            rows = self.loader(self.start, self.size)
        except Exception:  # noqa: BLE001
            self.signals.failed.emit(self.generation, self.start)
            return
        self.signals.ready.emit(self.generation, self.start, list(rows or []))


class VirtualBookModel(QAbstractTableModel):
    """百万行书库的窗口模型：只缓存视口附近的页，其余行只有编号。

    不能再用 QTableWidget 一本一本建 item：15k 本已经要 6 秒，百万本内存直接爆。
    这里 rowCount 直接等于筛选后的总数，data() 被 Paint 叫到时才按页取数据；
    排序/筛选/搜索已经全部在 SQL 里完成，滚动不会重新排全库。
    """

    PAGE_SIZE = 200
    MAX_PAGES = 12
    pageLoaded = Signal(int, int)

    def __init__(self, headers: list[str], formatter, parent=None):
        super().__init__(parent)
        self._headers = headers
        self._formatter = formatter
        self._loader = None
        self._total = 0
        self._pages: dict[int, list[dict]] = {}
        self._cache_order: list[int] = []
        self._failed: set[int] = set()
        self._loading: set[int] = set()
        self._generation = 0
        self._thread_pool = QThreadPool.globalInstance()
        self._workers: dict[tuple[int, int], _PageLoader] = {}

    def set_headers(self, headers: list[str]) -> None:
        self._headers = list(headers)
        if self._headers:
            self.headerDataChanged.emit(Qt.Horizontal, 0, len(self._headers) - 1)

    def set_source(self, loader, total: int, first_rows: list[dict] | None = None) -> None:
        self.beginResetModel()
        self._generation += 1
        self._loader = loader
        self._total = max(0, int(total))
        self._pages.clear()
        self._cache_order.clear()
        self._failed.clear()
        self._loading.clear()
        if first_rows:
            self._pages[0] = list(first_rows)
            self._cache_order.append(0)
        self.endResetModel()

    def _remember_page(self, start: int, rows: list[dict]) -> None:
        self._pages[start] = rows
        if start in self._cache_order:
            self._cache_order.remove(start)
        self._cache_order.append(start)
        while len(self._cache_order) > self.MAX_PAGES:
            old = self._cache_order.pop(0)
            self._pages.pop(old, None)
        self.pageLoaded.emit(start, len(rows))

    def _ensure_row(self, row: int) -> dict | None:
        page_start = (row // self.PAGE_SIZE) * self.PAGE_SIZE
        page = self._pages.get(page_start)
        if page is not None:
            offset = row - page_start
            return page[offset] if 0 <= offset < len(page) else None
        if self._loader is None or page_start in self._failed or page_start in self._loading:
            return None
        # 后台取页：深翻页 OFFSET 在百万库可能要几秒，绝不能卡住 Paint。
        self._loading.add(page_start)
        worker = _PageLoader(self._loader, page_start, self.PAGE_SIZE, self._generation)
        worker.setAutoDelete(False)
        self._workers[(self._generation, page_start)] = worker
        worker.signals.ready.connect(self._on_page_ready)
        worker.signals.failed.connect(self._on_page_failed)
        self._thread_pool.start(worker)
        return None

    def _on_page_ready(self, generation: int, start: int, rows: list[dict]) -> None:
        self._workers.pop((generation, start), None)
        if generation != self._generation:
            return
        self._loading.discard(start)
        if not rows:
            self._failed.add(start)
            return
        self._remember_page(start, rows)
        last = min(start + len(rows) - 1, self._total - 1)
        if last >= start:
            self.dataChanged.emit(
                self.index(start, 0), self.index(last, len(self._headers) - 1)
            )

    def _on_page_failed(self, generation: int, start: int) -> None:
        self._workers.pop((generation, start), None)
        if generation != self._generation:
            return
        self._loading.discard(start)
        self._failed.add(start)
        self.dataChanged.emit(
            self.index(start, 0),
            self.index(min(start + self.PAGE_SIZE - 1, self._total - 1), len(self._headers) - 1),
        )

    def row_object(self, row: int) -> dict | None:
        if row < 0 or row >= self._total:
            return None
        return self._ensure_row(row)

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else self._total

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._headers)

    def headerData(self, section, orientation, role=Qt.DisplayRole):  # noqa: N802
        if orientation != Qt.Horizontal:
            return None
        if role == Qt.DisplayRole and 0 <= section < len(self._headers):
            return self._headers[section]
        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignCenter)
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self.row_object(index.row())
        if row is None:
            if role == Qt.DisplayRole and index.column() == 0:
                start = (index.row() // self.PAGE_SIZE) * self.PAGE_SIZE
                if start in self._loading:
                    return "正在读取…"
                if start in self._failed:
                    return "这一页读取失败"
            return None
        values, tips, aligns = self._formatter(row)
        col = index.column()
        if role == Qt.DisplayRole:
            return values[col] if col < len(values) else ""
        if role == Qt.ToolTipRole:
            value = tips[col] if col < len(tips) else ""
            return value if value else None
        if role == Qt.TextAlignmentRole:
            return int(aligns.get(col, Qt.AlignLeft | Qt.AlignVCenter))
        if role == Qt.UserRole:
            return row.get("book_id")
        return None

    def flags(self, index):
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable


class LibraryHeader(QHeaderView):
    """带筛选箭头的表头：点列右侧箭头筛这一列，点其他位置仍是排序。

    箭头区域刻意避开列与列之间的拖拽热区，否则会抢掉用户调列宽的手势。
    """

    filterClicked = Signal(int, QPoint)
    contextMenuRequested = Signal(int, QPoint)
    FILTER_ZONE = 18
    RESIZE_MARGIN = 7

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self._filter_press = -1
        self._active_columns: set[int] = set()
        self.setSectionsClickable(True)
        self.setMouseTracking(True)

    def set_active_columns(self, columns: set[int]) -> None:
        if columns == self._active_columns:
            return
        self._active_columns = set(columns)
        self.viewport().update()

    def _filter_column_at(self, pos: QPoint) -> int:
        index = self.logicalIndexAt(pos)
        if index < 0:
            return -1
        start = self.sectionViewportPosition(index)
        end = start + self.sectionSize(index)
        # 右侧留 7px 给列宽拖拽，只认箭头附近这一小段
        if end - self.FILTER_ZONE <= pos.x() < end - self.RESIZE_MARGIN:
            return index
        return -1

    def paintSection(self, painter: QPainter, rect: QRect, logicalIndex: int) -> None:  # noqa: N802
        super().paintSection(painter, rect, logicalIndex)
        if logicalIndex < 0:
            return
        active = logicalIndex in self._active_columns
        c = theme.palette()
        color = QColor(c["accent"] if active else c["muted2"])
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        x = rect.right() - 9
        y = rect.center().y() - 1
        if active:
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawPolygon(QPolygon([
                QPoint(x - 4, y - 2), QPoint(x + 4, y - 2), QPoint(x, y + 3),
            ]))
        else:
            painter.setPen(QPen(color, 1))
            painter.drawLine(x - 4, y - 2, x + 4, y - 2)
            painter.drawLine(x + 4, y - 2, x, y + 3)
            painter.drawLine(x, y + 3, x - 4, y - 2)
        painter.restore()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            index = self._filter_column_at(event.position().toPoint())
            if index >= 0:
                self._filter_press = index
                event.accept()
                return
        self._filter_press = -1
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._filter_press >= 0:
            index = self._filter_press
            self._filter_press = -1
            if event.button() == Qt.LeftButton:
                self.filterClicked.emit(index, self.mapToGlobal(event.position().toPoint()))
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        index = self.logicalIndexAt(event.pos())
        if index >= 0:
            self.contextMenuRequested.emit(index, event.globalPos())
            event.accept()
            return
        super().contextMenuEvent(event)


class LibraryTable(QTableView):
    """按视口比例分列；行数据由 VirtualBookModel 按页提供。"""

    # 顺序：名称 来源 状态 分类 字符 文件大小 版本 条目 归档 云端 导入日期 格式 备份 星级 已洗
    COLUMN_RATIOS = (
        0.166, 0.100, 0.060, 0.093, 0.082, 0.082,
        0.048, 0.050, 0.075, 0.093, 0.050, 0.055, 0.050,
    )
    select_all_requested = Signal()
    select_all_filtered_requested = Signal()
    headerRebuilt = Signal(object)

    def __init__(self, parent=None, ctx=None):
        super().__init__(parent)
        self._ctx = ctx
        self._loading_layout = False
        self._fitting = False
        self._user_resized = False
        self._headers: list[str] = []
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(32)
        self.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.setHorizontalHeader(LibraryHeader(self))
        self._connect_header(self.horizontalHeader())
        self.setShowGrid(False)
        self.setAlternatingRowColors(False)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.ElideRight)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)

    def _connect_header(self, header) -> None:
        """把表头通用行为/信号接到表格；重建表头后要再调一次。"""
        header.setFixedHeight(34)
        header.setMinimumSectionSize(38)
        header.setStretchLastSection(False)
        header.setSectionsClickable(True)
        # 拖拽列头可自定义列顺序（只改视觉顺序，模型逻辑列号不变）
        header.setSectionsMovable(True)
        # Interactive：拖列头分隔线可以改列宽
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.sectionResized.connect(self._on_section_resized)
        header.sectionMoved.connect(self._on_section_moved)
        if isinstance(header, LibraryHeader):
            header.contextMenuRequested.connect(self._show_column_menu)

    def set_header_texts(self, texts: list[str]) -> None:
        self._headers = list(texts)
        model = self.model()
        if model is not None and hasattr(model, "set_headers"):
            model.set_headers(texts)

    # ---------- 列顺序 / 显隐持久化 ----------
    def _column_count(self) -> int:
        model = self.model()
        return model.columnCount() if model is not None else len(self._headers)

    def load_column_layout(self) -> None:
        """启动时按 config 恢复列显隐与顺序；列号越界或缺列自动补回默认。"""
        if self._ctx is None:
            return
        count = self._column_count()
        if count <= 0:
            return
        saved = self._ctx.config.get("library_columns", None) or {}
        order = [int(x) for x in (saved.get("order") or []) if isinstance(x, (int, float)) and 0 <= int(x) < count]
        hidden = [int(x) for x in (saved.get("hidden") or []) if isinstance(x, (int, float)) and 0 <= int(x) < count]
        # 缺失的可见列补到默认尾部，保证新加列也能显示
        for i in range(count):
            if i not in order and i not in hidden:
                order.append(i)
        header = self.horizontalHeader()
        self._loading_layout = True
        try:
            # 先全部可见，在连续位置上重排；已在目标位的列跳过（否则 moveSection 会错位）
            for i in range(count):
                self.setColumnHidden(i, False)
            target = order + [i for i in range(count) if i not in order]
            for new_pos, logical in enumerate(target):
                if header.visualIndex(logical) != new_pos:
                    header.moveSection(logical, new_pos)
            for i in hidden:
                self.setColumnHidden(i, True)
        finally:
            self._loading_layout = False

    def save_column_layout(self) -> None:
        if self._ctx is None or self._loading_layout:
            return
        count = self._column_count()
        header = self.horizontalHeader()
        visible = [i for i in range(count) if not self.isColumnHidden(i)]
        order = sorted(visible, key=lambda i: header.visualIndex(i))
        hidden = [i for i in range(count) if self.isColumnHidden(i)]
        self._ctx.config.set("library_columns", {"order": order, "hidden": hidden})
        self._ctx.config.save()

    def _on_section_moved(self, _logical: int, _old_vis: int, _new_vis: int) -> None:
        self.save_column_layout()

    def _toggle_column(self, logical: int, visible: bool) -> None:
        if not visible:
            # 保底：至少留一列可见，避免整表空白
            others_visible = any(
                not self.isColumnHidden(i) for i in range(self._column_count()) if i != logical
            )
            if not others_visible:
                return
        self.setColumnHidden(logical, not visible)
        self.save_column_layout()
        self.reset_fit()

    def _reset_column_layout(self) -> None:
        count = self._column_count()
        if self._ctx is not None:
            self._ctx.config.set("library_columns", {"order": list(range(count)), "hidden": []})
            self._ctx.config.save()
        # moveSection 无法从乱序可靠归位，换一个新表头即回到默认顺序、全可见。
        self._loading_layout = True
        try:
            new_header = LibraryHeader(self)
            self.setHorizontalHeader(new_header)
            self._connect_header(new_header)
        finally:
            self._loading_layout = False
        self.headerRebuilt.emit(new_header)
        self.reset_fit()

    def _show_column_menu(self, index: int, global_pos) -> None:
        menu = QMenu(self)
        model = self.model()
        count = self._column_count()
        # 按当前视觉顺序列出列，菜单顺序和界面一致
        header = self.horizontalHeader()
        vis_order = sorted(range(count), key=lambda i: header.visualIndex(i))
        for logical in vis_order:
            if logical < 0:
                continue
            title = self._headers[logical] if logical < len(self._headers) else str(logical)
            action = menu.addAction(title)
            action.setCheckable(True)
            action.setChecked(not self.isColumnHidden(logical))
            action.toggled.connect(lambda checked, lg=logical: self._toggle_column(lg, checked))
        menu.addSeparator()
        reset_action = menu.addAction("恢复默认列布局")
        reset_action.triggered.connect(self._reset_column_layout)
        menu.addSeparator()
        # 保留旧入口：筛选当前列
        filter_action = menu.addAction("筛选此列…")
        filter_action.triggered.connect(
            lambda: self.horizontalHeader().filterClicked.emit(index, global_pos)
        )
        menu.exec(global_pos)

    def set_filter_columns(self, columns: set[int]) -> None:
        header = self.horizontalHeader()
        if isinstance(header, LibraryHeader):
            header.set_active_columns(columns)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_A and (event.modifiers() & Qt.ControlModifier):
            event.accept()
            # 长按 Ctrl+A 时 Qt 会连续发 autoRepeat；每一下都触发全选会让
            # 窗口看起来卡死，只认第一次。Ctrl+A 和 Ctrl+Shift+A 都按
            # 「全选当前筛选结果」处理，避免用户以为只选了当前页。
            if event.isAutoRepeat():
                return
            self.select_all_filtered_requested.emit()
            return
        super().keyPressEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if not self._user_resized:
            self.fit_columns()

    def _on_section_resized(self, _index: int, _old_size: int, _new_size: int) -> None:
        if not self._fitting:
            self._user_resized = True

    def fit_columns(self) -> None:
        if self._fitting:
            return
        width = max(0, self.viewport().width() - 2)
        model = self.model()
        count = model.columnCount() if model is not None else len(self.COLUMN_RATIOS)
        count = min(count, len(self.COLUMN_RATIOS))
        cols = [i for i in range(count) if not self.isColumnHidden(i)]
        if width <= 0 or not cols:
            return
        total_ratio = sum(self.COLUMN_RATIOS[i] for i in cols) or 1.0
        self._fitting = True
        try:
            used = 0
            for n, index in enumerate(cols):
                if n == len(cols) - 1:
                    # 最后一列吃掉余数：逐列取整的累计误差会多出几像素，
                    # 就够挤出一条横向滚动条，把最右边的列顶到屏幕外。
                    size = max(38, width - used)
                else:
                    size = max(38, int(width * self.COLUMN_RATIOS[index] / total_ratio))
                self.setColumnWidth(index, size)
                used += size
        finally:
            self._fitting = False

    def reset_fit(self) -> None:
        """布局代码自己改过列宽（隐藏列等）后，把「用户拖过」的标记清掉重铺一次。"""
        self._user_resized = False
        self.fit_columns()


class LibraryDelegate(QStyledItemDelegate):
    """列分组浅底 + 横竖分隔 + 斑马纹 + 蓝色/纸色选中。"""

    LIGHT_GROUPS = {0: "#FFFFFF", 1: "#FBF8F2", 2: "#F5F1E8", 3: "#FDFCF9"}
    DARK_GROUPS = {0: "#1D1F25", 1: "#202329", 2: "#23262E", 3: "#1E2026"}

    @staticmethod
    def _group(column: int) -> int:
        # 名称+来源 / 完结~文件大小 / 版本~同步 / 日期往后
        if column <= 1:
            return 0
        if column <= 5:
            return 1
        if column <= 8:
            return 2
        return 3

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        painter.save()
        painter.setClipRect(opt.rect)
        c = theme.palette()
        dark = theme.current_mode() == "dark"
        selected = bool(opt.state & QStyle.State_Selected)
        group = self._group(index.column())
        row = index.row()
        if selected:
            bg = QColor(c["selection_bg"])
            text = QColor(c["selection_text"])
        else:
            bg = QColor((self.DARK_GROUPS if dark else self.LIGHT_GROUPS)[group])
            text_color = index.data(Qt.ForegroundRole)
            text = QColor(text_color) if isinstance(text_color, QColor) else QColor(c["text"])
            if row % 2 == 1:
                overlay = QColor(255, 255, 255, 6) if dark else QColor(40, 30, 10, 6)
                painter.fillRect(opt.rect, bg)
                painter.fillRect(opt.rect, overlay)
                bg = None
        if bg is not None:
            painter.fillRect(opt.rect, bg)

        rect = QRect(opt.rect)
        # 选中的行左侧一条淡蓝/墨色指示，避免只靠底色判断
        if selected and index.column() == 0:
            bar = QColor(c["nav_sel_bar"])
            painter.fillRect(QRect(rect.left(), rect.top(), 3, rect.height()), bar)
            rect.setLeft(rect.left() + 3)

        # 横竖线自己画，避免 QSS gridline 太淡看不出列分组；选中行不画网格，保持整条高亮干净
        if not selected:
            grid = QColor(c["border2"])
            painter.setPen(QPen(grid, 1))
            painter.drawLine(rect.bottomLeft(), rect.bottomRight())
            if index.column() > 0:
                # 画在单元格左边缘，后画的单元格不会盖掉它
                painter.drawLine(rect.topLeft(), rect.bottomLeft())

        content = opt.text.replace("\n", " ")
        if content:
            font = opt.font
            if selected and index.column() == 0:
                font = QFont(font)
                font.setWeight(QFont.DemiBold)
            painter.setFont(font)
            fm = QFontMetrics(font)
            inner = rect.adjusted(8, 0, -8, 0)
            elided = fm.elidedText(content, Qt.ElideRight, max(0, inner.width()))
            painter.setPen(QPen(text))
            painter.drawText(inner, int(opt.displayAlignment) | int(Qt.AlignVCenter), elided)
        painter.restore()

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(0, 32)


class DraggableButton(QPushButton):
    def __init__(self, action_id: str, text: str, parent=None):
        super().__init__(text, parent)
        self.action_id = action_id
        self.edit_mode = False
        self._press_at: QPoint | None = None
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(28)

    def set_edit_mode(self, enabled: bool) -> None:
        self.edit_mode = enabled
        self.setCursor(Qt.OpenHandCursor if enabled else Qt.PointingHandCursor)
        self.setProperty("draggable", "true" if enabled else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self.edit_mode and event.button() == Qt.LeftButton:
            self._press_at = event.position().toPoint()
            event.accept()
            return
        self._press_at = None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self.edit_mode and self._press_at is not None and event.buttons() & Qt.LeftButton:
            if (event.position().toPoint() - self._press_at).manhattanLength() >= QApplication.startDragDistance():
                drag = QDrag(self)
                mime = QMimeData()
                mime.setData(ACTION_MIME, self.action_id.encode("utf-8"))
                drag.setMimeData(mime)
                drag.exec(Qt.MoveAction)
                self._press_at = None
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self.edit_mode:
            self._press_at = None
            event.accept()
            return
        super().mouseReleaseEvent(event)


class _BarFrame(QFrame):
    dropped_at = Signal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasFormat(ACTION_MIME):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasFormat(ACTION_MIME):
            action_id = bytes(event.mimeData().data(ACTION_MIME)).decode("utf-8")
            self.dropped_at.emit(action_id, int(event.position().x()))
            event.acceptProposedAction()
            return
        super().dropEvent(event)


class _DrawerFrame(QFrame):
    dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasFormat(ACTION_MIME):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasFormat(ACTION_MIME):
            self.dropped.emit(bytes(event.mimeData().data(ACTION_MIME)).decode("utf-8"))
            event.acceptProposedAction()
            return
        super().dropEvent(event)


class LibraryActionBar(QWidget):
    """底部单行工具条 + 可拖入/拖回的更多操作抽屉。"""

    DEFAULT_VISIBLE = ("rename", "dedupe", "complete", "classify")

    def __init__(self, ctx, actions: list[dict], parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.actions = actions
        self.by_id = {a["id"]: a for a in actions}
        self.all_ids = [a["id"] for a in actions]
        self.order = list(self.all_ids)
        self.visible_ids = list(self.DEFAULT_VISIBLE)
        self.edit_mode = False
        self.drawer_open = False
        self.buttons: dict[str, DraggableButton] = {}
        # 宽度不够时自动收进抽屉的那几个（只影响显示，不动用户存的布局）
        self._overflow_ids: list[str] = []
        self._laying_out = False
        self._fit_pending = False
        self._drawer_empty = None
        self._load_layout()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        self.drawer = _DrawerFrame(self.parentWidget())
        self.drawer.setObjectName("actionDrawer")
        self.drawer_layout = QVBoxLayout(self.drawer)
        self.drawer_layout.setContentsMargins(9, 7, 9, 8)
        self.drawer_layout.setSpacing(6)
        self.drawer_hint = QLabel("拖动按钮排序；从工具条拖回这里可以收起")
        self.drawer_hint.setObjectName("drawerHint")
        self.drawer_layout.addWidget(self.drawer_hint)
        self.drawer_grid = QGridLayout()
        self.drawer_grid.setHorizontalSpacing(6)
        self.drawer_grid.setVerticalSpacing(6)
        for col in range(7):
            self.drawer_grid.setColumnStretch(col, 1)
        self.drawer_layout.addLayout(self.drawer_grid)
        shadow = QGraphicsDropShadowEffect(self.drawer)
        shadow.setBlurRadius(26)
        shadow.setOffset(0, 5)
        shadow.setColor(QColor(0, 0, 0, 45))
        self.drawer.setGraphicsEffect(shadow)
        self.drawer.dropped.connect(self._remove_action)
        self.drawer.hide()

        self.bar = _BarFrame(self)
        self.bar.setObjectName("actionBar")
        self.bar_layout = QHBoxLayout(self.bar)
        self.bar_layout.setContentsMargins(5, 4, 5, 4)
        self.bar_layout.setSpacing(5)
        self.bar.dropped_at.connect(self._drop_on_bar)
        root.addWidget(self.bar)
        # 工具条自己不许把页面撑宽：装不下就自动收进抽屉，绝不把右侧滚动条挤出屏幕
        self.bar.setMinimumWidth(0)
        self.setMinimumWidth(0)

        self.more_btn = QPushButton("更多操作")
        self.more_btn.setCheckable(True)
        self.more_btn.toggled.connect(self._toggle_drawer)
        self.custom_btn = QPushButton("自定义")
        self.custom_btn.setObjectName("customize")
        self.custom_btn.setCheckable(True)
        self.custom_btn.toggled.connect(self._toggle_edit)

        self._rebuild()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._place_drawer()
        self._layout_overflow()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._place_drawer()
        # 窗口变窄/变宽后重新分配：防抖一次，避免在 resize 里当场重排引发回调
        self.schedule_fit()

    def _place_drawer(self) -> None:
        if not self.drawer_open:
            return
        page = self.parentWidget()
        if page is None:
            return
        top_left = self.mapTo(page, self.rect().topLeft())
        width = min(900, max(0, self.width()))
        self.drawer.setFixedWidth(width)
        # _rebuild 后立即取 sizeHint 会读到旧高度，抽屉只露出几像素；先让网格重排。
        self.drawer_layout.activate()
        self.drawer_grid.activate()
        self.drawer.adjustSize()
        height = max(
            self.drawer.sizeHint().height(),
            self.drawer_layout.sizeHint().height(),
            self.drawer_grid.sizeHint().height() + 40,
            96,
        )
        y = max(0, top_left.y() - height - 6)
        x = top_left.x() + max(0, self.width() - width)
        self.drawer.setGeometry(x, y, width, height)
        self.drawer.raise_()

    # ---------- 持久化 ----------
    def _load_layout(self) -> None:
        saved = self.ctx.config.get("library_toolbar_order", []) or []
        visible_setting = self.ctx.config.get("library_toolbar_visible", None)
        order = [str(x) for x in saved if str(x) in self.by_id]
        for action_id in self.all_ids:
            if action_id not in order:
                order.append(action_id)
        self.order = order
        if visible_setting is None:
            # 第一次用：给 5 个常用入口；之后完全按用户拖出来的结果，不再强行补回
            self.visible_ids = list(self.DEFAULT_VISIBLE)
        else:
            self.visible_ids = [str(x) for x in (visible_setting or []) if str(x) in self.by_id]
        # 「发布目录」不占用工具条：常驻入口放在状态栏（只在需要发布时出现），
        # 工具条多一个长按钮会把窗口最小宽度撑大，右侧滚动条和缩放键会被挤出屏幕。
        if not self.ctx.config.get("publish_toolbar_removed", False):
            if "publish" in self.visible_ids:
                self.visible_ids.remove("publish")
                self.ctx.config.set("library_toolbar_visible", list(self.visible_ids))
            self.ctx.config.set("publish_toolbar_removed", True)
            self.ctx.config.save()

        # 「扫结尾判完结」不进工具条：7 个字的长按钮会把窗口最小宽度再撑大一截，
        # 右侧「归档」列和表格的竖向滚动条就被挤出屏幕（和当初「发布目录」同一个坑）。
        # 入口放「更多操作」抽屉里，待整理页的「更多…」也有。
        if not self.ctx.config.get("library_toolbar_tail_complete_moved", False):
            if "tail_complete" in self.visible_ids:
                self.visible_ids.remove("tail_complete")
                self.order = list(self.visible_ids) + [x for x in self.order if x not in self.visible_ids]
                self.ctx.config.set("library_toolbar_visible", list(self.visible_ids))
                self.ctx.config.set("library_toolbar_order", list(self.order))
            self.ctx.config.set("library_toolbar_tail_complete_moved", True)
            self.ctx.config.save()

    def _save_layout(self) -> None:
        hidden = [x for x in self.order if x not in self.visible_ids]
        self.order = list(self.visible_ids) + hidden
        self.ctx.config.set("library_toolbar_order", list(self.order))
        self.ctx.config.set("library_toolbar_visible", list(self.visible_ids))
        self.ctx.config.save()

    # ---------- 布局 ----------
    def _make_button(self, action_id: str, parent) -> "DraggableButton":
        spec = self.by_id[action_id]
        btn = DraggableButton(action_id, spec["text"], parent)
        if spec.get("primary"):
            btn.setObjectName("primary")
        if spec.get("tip"):
            btn.setToolTip(spec["tip"])
        btn.clicked.connect(lambda _=False, aid=action_id: self._invoke(aid))
        # 宽度只取自己的 sizeHint：抽屉网格里列宽由同列最长的按钮决定，
        # 不让它横向拉伸，「打开目录」就不会被旁边的长按钮撑成一条。
        btn.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        btn.set_edit_mode(self.edit_mode)
        return btn

    def _rebuild(self) -> None:
        while self.bar_layout.count():
            item = self.bar_layout.takeAt(0)
            widget = item.widget()
            if widget is not None and widget not in (self.more_btn, self.custom_btn):
                widget.deleteLater()
        while self.drawer_grid.count():
            item = self.drawer_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        self.buttons.clear()
        self._overflow_ids = []
        # 每个动作只造一个按钮，先挂在工具条上；再由 _layout_overflow 决定谁留、谁进抽屉
        for action_id in self.order:
            self.buttons[action_id] = self._make_button(action_id, self.bar)

        self.bar_layout.addStretch(1)
        self.bar_layout.addWidget(self.more_btn)
        self.bar_layout.addWidget(self.custom_btn)
        self._layout_overflow(force=True)

        self.drawer_hint.setText(
            "拖动按钮排序；从工具条拖回这里可以收起" if self.edit_mode
            else "更多操作。点「自定义」后可以拖动排序，也能把这里的按钮拖到工具条上"
        )
        if self.drawer_open:
            self._place_drawer()
            self.drawer.show()
            # 拖入/拖出会重排网格，sizeHint 要等布局事件跑完才准。
            QTimer.singleShot(0, self._place_drawer)
        else:
            self.drawer.hide()

    def _in_bar(self) -> list[str]:
        return [x for x in self.visible_ids if x not in self._overflow_ids]

    def _fill_bar(self) -> None:
        for action_id in self.order:
            btn = self.buttons.get(action_id)
            if btn is None:
                continue
            self.bar_layout.removeWidget(btn)
            self.drawer_grid.removeWidget(btn)
            btn.hide()
        for action_id in self._in_bar():
            btn = self.buttons.get(action_id)
            if btn is None:
                continue
            # 插在末尾的 stretch / 「更多操作」「自定义」之前
            self.bar_layout.insertWidget(max(0, self.bar_layout.count() - 3), btn)
            btn.show()

    def _fill_drawer(self) -> None:
        while self.drawer_grid.count():
            item = self.drawer_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
        if self._drawer_empty is not None:
            self._drawer_empty.deleteLater()
            self._drawer_empty = None
        ids = [x for x in self.order if x not in self._in_bar()]
        for index, action_id in enumerate(ids):
            btn = self.buttons.get(action_id)
            if btn is None:
                continue
            self.drawer_grid.addWidget(btn, index // 7, index % 7)
            btn.show()
        if not ids:
            empty = QLabel("已全部固定在工具条上。拖动工具条按钮可以调顺序。")
            empty.setObjectName("drawerHint")
            self.drawer_grid.addWidget(empty, 0, 0, 1, 7)
            self._drawer_empty = empty
        self.drawer_grid.invalidate()

    def _avail_width(self) -> int:
        """工具条实际能用的宽度：按窗口算，不按自己算。

        按自己算会死循环——按钮把工具条撑宽，工具条又「量着够用」，永远不触发收纳。
        """
        win = self.window()
        try:
            origin = self.mapTo(win, QPoint(0, 0)).x()
        except Exception:  # noqa: BLE001 - 还没挂到窗口上时
            origin = 0
        width = win.width() - origin - 12 if win is not None else 0
        if width < 240:
            width = self.bar.width() if self.bar.width() > 240 else self.width()
        return width

    def _layout_overflow(self, force: bool = False) -> None:
        """按当前宽度决定工具条能放几个按钮，放不下的收进抽屉。

        窗口一窄就把整页撑宽、右侧滚动条被挤出屏幕，这个坑踩过两次（发布目录、扫结尾判完结），
        所以这里反过来做：宁可少显示几个按钮。
        """
        if self._laying_out:
            return
        self._laying_out = True
        before = list(self._overflow_ids)
        try:
            width = self._avail_width()
            if self.edit_mode or width < 260:
                overflow: list[str] = []          # 编辑态 / 还没完成布局：全摆出来
            else:
                # 直接拿真实布局量：先把所有按钮都放进工具条，装不下就从右往左一个一个收
                self._overflow_ids = []
                self._fill_bar()
                self.bar_layout.activate()
                overflow = []
                limit = width - 2
                for action_id in reversed(self.visible_ids):
                    if self.bar_layout.minimumSize().width() <= limit:
                        break
                    btn = self.buttons.get(action_id)
                    if btn is None:
                        continue
                    btn.hide()
                    overflow.insert(0, action_id)
                    self.bar_layout.activate()
            # 无论收纳结果变没变都要重填：上面测量时 _fill_bar() 会把抽屉里的按钮也摘掉，
            # 若这里因为「结果没变」跳过 _fill_drawer()，抽屉就永远是空的（更多操作为空）。
            self._overflow_ids = overflow
            self._fill_bar()
            self._fill_drawer()
            if force or overflow != before:
                self.bar_layout.activate()
                self.bar.updateGeometry()
                self.updateGeometry()
                if self.drawer_open:
                    QTimer.singleShot(0, self._place_drawer)
        finally:
            self._laying_out = False

    def _on_deferred_fit(self) -> None:
        self._fit_pending = False
        self._layout_overflow()

    def schedule_fit(self) -> None:
        """外面（页面的 resizeEvent）喊一声就重排一次，防抖。"""
        if not self._fit_pending:
            self._fit_pending = True
            QTimer.singleShot(0, self._on_deferred_fit)

    def button(self, action_id: str) -> QPushButton | None:
        return self.buttons.get(action_id)

    def _invoke(self, action_id: str) -> None:
        if self.edit_mode:
            return
        spec = self.by_id.get(action_id)
        if spec is None:
            return
        try:
            spec["slot"]()
        except Exception:  # noqa: BLE001
            # 页面自己的操作会弹错误；这里只兜底，不把异常吞成静默
            import traceback
            traceback.print_exc()

    def _toggle_drawer(self, checked: bool) -> None:
        self.drawer_open = bool(checked)
        if self.drawer_open:
            self._place_drawer()
            self.drawer.show()
            self.drawer.raise_()
            # 刚 show 出来时网格还没排完，sizeHint 偏小会把抽屉压扁；布局事件跑完再量一次
            QTimer.singleShot(0, self._place_drawer)
            # 点窗口里任何别的地方都收起抽屉（编辑态除外：那会儿正在拖按钮）
            app = QApplication.instance()
            if app is not None:
                app.installEventFilter(self)
        else:
            self.drawer.hide()
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)

    def _hit_drawer(self, widget) -> bool:
        """这个控件是不是抽屉/「更多操作」「自定义」自己人。

        obj 可能是 QWindow（过滤器装在 QApplication 上），QWindow 没有 parentWidget()，
        取不到父控件就当不是自己人，别在这里抛异常——eventFilter 里抛出去会连锁污染
        其它过滤器，表现为点任何按钮都弹「无法上传 / eventFilter 出错」。
        """
        guard = 0
        while widget is not None and guard < 64:
            if widget in (self.drawer, self.more_btn, self.custom_btn):
                return True
            getter = getattr(widget, "parentWidget", None)
            widget = getter() if callable(getter) else None
            guard += 1
        return False

    def eventFilter(self, obj, event):  # noqa: N802
        if event.type() == QEvent.MouseButtonPress and self.drawer_open and not self.edit_mode:
            try:
                pos = event.globalPosition().toPoint()
            except AttributeError:  # Qt5 风格事件
                pos = event.globalPos()
            try:
                inside = self._hit_drawer(obj) or self._hit_drawer(QApplication.widgetAt(pos))
            except Exception:
                inside = True
            if not inside:
                self.more_btn.setChecked(False)
        return super().eventFilter(obj, event)

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)

    def _toggle_edit(self, checked: bool) -> None:
        self.edit_mode = bool(checked)
        self.custom_btn.setText("完成" if self.edit_mode else "自定义")
        if self.edit_mode:
            self.drawer_open = True
            self.more_btn.setChecked(True)
            self._place_drawer()
            self.drawer.show()
            self.drawer.raise_()
        else:
            self.drawer_open = False
            self.more_btn.setChecked(False)
            self.drawer.hide()
        for btn in self.buttons.values():
            btn.set_edit_mode(self.edit_mode)
        self._layout_overflow(force=True)
        self.drawer_hint.setText(
            "拖动按钮排序；从工具条拖回这里可以收起" if self.edit_mode
            else "更多操作。点「自定义」后可以拖动排序，也能把这里的按钮拖到工具条上"
        )

    # ---------- 拖拽 ----------
    def _drop_on_bar(self, action_id: str, x: int) -> None:
        if not self.edit_mode:
            return
        index = len(self.visible_ids)
        for i, aid in enumerate(self.visible_ids):
            btn = self.buttons.get(aid)
            if btn is None:
                continue
            center = btn.geometry().center().x()
            if x < center:
                index = i
                break
        self._move_to_bar(action_id, index)

    def _move_to_bar(self, action_id: str, index: int) -> None:
        if action_id not in self.by_id:
            return
        if action_id in self.visible_ids:
            old = self.visible_ids.index(action_id)
            self.visible_ids.pop(old)
            if old < index:
                index -= 1
        index = max(0, min(index, len(self.visible_ids)))
        self.visible_ids.insert(index, action_id)
        self._save_layout()
        self._rebuild()

    def _remove_action(self, action_id: str) -> None:
        if not self.edit_mode or action_id not in self.visible_ids:
            return
        self.visible_ids.remove(action_id)
        self._save_layout()
        self._rebuild()


def build_default_actions(page) -> list[dict]:
    """书库页的操作入口；id 用于持久化，改文案不影响排序。"""
    return [
        {"id": "rename", "text": "批量重命名", "slot": page._regex_clean,
         "tip": "对选中的项用自定义正则批量改名称/来源；Ctrl+A 全选整个筛选结果，预览后再应用"},
        {"id": "dedupe", "text": "重复检查", "slot": page._scan_same_books,
         "tip": "扫描名称主体相同的项，列出疑似重复；只提示，不自动合并/删除"},
        {"id": "complete", "text": "标记完成", "slot": page._set_completion,
         "tip": "选中的项一起改状态（已完成 / 进行中 / 未知）；只改本地记录"},
        {"id": "tail_complete", "text": "扫结尾判完结", "slot": page._scan_completion_by_tail,
         "tip": "读每本书正文的最后一小段，判断是不是已经完结；选中就只扫选中那几本。"
                "扫完出清单，勾哪些就写哪些，只改完结状态"},
        {"id": "archive", "text": "本地 ZIP 归档", "slot": page._archive_selected,
         "tip": "把选中书的正文压进 Archive 下的 ZIP 字母包；本地副本保留 3 天后自动删，书库记录保留"},
        {"id": "clean_sync", "text": "自动清洗并同步", "slot": page._clean_sync_action,
         "tip": "普通档走自动洗：对选中的书逐本闭环，本地缺则从归档包取回 → 清洗广告 → 重传覆盖云端 → 替换归档包 → 删旧版本。未选中的不动"},
        {"id": "body_review", "text": "精洗复核", "slot": page._body_review_action,
         "tip": "重点档人工精洗：先只读出原/清洗后对照表（字数、章节、删行、被删样例），逐本勾选采纳或保留，确认后才写回正本；"
                "写回传缤纷云备份盘，小蓝旧本记清单周末手动删"},
        {"id": "classify", "text": "识别分类", "slot": page._retag,
         "tip": "从正文「内容标签」行 + 原始文件名括号里认分类。选中就只跑选中那几项"},
        {"id": "intro_preview", "text": "重刷简介预览", "slot": page._intro_preview_action,
         "tip": "扫描简介里还带广告句/站点统计/谐音群号的书，回文件开头重抽新简介做对照；"
                "只预览不回填，取不到本地/归档文件的本会跳过"},
        {"id": "open", "text": "打开目录", "slot": page._open_library_folder, "tip": "打开本地资料目录"},
        {"id": "csv", "text": "导出 CSV", "slot": lambda: page._export("csv")},
        {"id": "json", "text": "导出 JSON", "slot": lambda: page._export("json")},
        {"id": "trash", "text": "移入最近删除", "slot": page._trash_selected},
        {"id": "upload_selected", "text": "上传选中到主网盘", "slot": page._upload_selected,
         "tip": "选中一项或多项（Ctrl/Shift 多选）后点这里；已在云端校验通过的会自动跳过"},
        {"id": "upload_pending", "text": "上传全部待上传", "slot": page._upload_pending},
        {"id": "reidentify", "text": "按文件名识别", "slot": page._reidentify},
        {"id": "device_sync", "text": "同步 / 归位设备共享", "slot": page._sync_device_share,
         "tip": "新文件按批次归位；已入库但仍在设备共享的文件逐本选择"},
        {"id": "device_quarantine", "text": "清空已判重区", "slot": page._clear_device_quarantine,
         "tip": "查看并清理「设备共享/_已判重」里留档的重复文件；判重时不会直接删，只挪到这儿"},
        {"id": "stale_cleanup", "text": "处理旧名副本", "slot": page._clear_stale_cloud_copies,
         "tip": "同一本书在云端还留着旧名字的文件时，挪进「_旧版/书名」留档（不删）；"
                "同一路径重复记账的只清记录"},
        {"id": "mobile", "text": "导出手机脚本", "slot": page._export_mobile_script},
        {"id": "publish", "text": "发布目录", "slot": page._publish_catalogs,
         "tip": "一次跑两件事：生成手机云库索引 JSONL.GZ、生成 HTML 索引，然后依次传到网盘。"
                "平时不自动跑；云端数据变了会提示你点这里"},
    ]
