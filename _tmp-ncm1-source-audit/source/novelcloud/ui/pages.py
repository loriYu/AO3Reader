"""各功能页面：书库、导入、任务、待确认、密码库、规则词库、日志、设置。"""
from __future__ import annotations

import logging
import math
import os
import re
from datetime import datetime
import shutil
import threading
import time
import zipfile
from pathlib import Path

from PySide6.QtCore import (
    QItemSelectionModel,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QThread,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QProgressDialog,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QDoubleSpinBox,
    QStackedWidget,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..constants import COMPLETION_LABELS, Completion, ContentKind, TaskStatus, TaskType
from ..core import autostart
from ..core.logs import audit
from ..core.util import format_local_time, human_size
from ..modules.adclean import clean_head, DEFAULT_DROP_RULES
from ..modules.ad_gen import generate_ad_rule
from ..modules.archive import find_seven_zip, list_archive_names
from ..modules.accounts import ACCOUNT_KINDS, normalize_base_url
from ..modules.library import (
    AUTHOR_STATE_DIFFERENT,
    AUTHOR_STATE_SAME,
    AUTHOR_STATE_UNKNOWN,
    author_key_of,
)
from ..modules.passwords import parse_bulk_lines
from ..modules.reasons import (
    CATEGORY_HINTS, CATEGORY_SAME, CATEGORY_VERSION, ORDER, SCAN_BROKEN, SCAN_CUT,
    SCAN_MAYBE, categories_of, scan_kind, short_note, summarize,
)
from ..modules.webdav import index_spans
from . import prompts
from .theme import palette
from .library_widgets import (
    LibraryActionBar,
    LibraryDelegate,
    LibraryTable,
    VirtualBookModel,
    build_default_actions,
)
from .dialogs import (
    ArchivePasswordDialog,
    BookDetailDialog,
    ConfirmBookDialog,
    EditBookDialog,
    ImportConfirmDialog,
    NameRuleDialog,
    PasswordEntryDialog,
    RegexCleanDialog,
    ReidentifyDialog,
    SameBookDialog,
    SplitBookDialog,
    ask_multiline,
    ask_text,
)


class BoxTick(QCheckBox):
    """批量列的方框：空心 = 没勾，勾上 = 方框里一个勾。

    QCheckBox 放进窄单元格时，文字「选」会被裁成半个字（看起来像个怪符号），
    干脆自己画：固定 16 px 方框，不随主题/DPI 变形。
    """

    BOX = 16

    def __init__(self, parent=None, size: int = 22):
        super().__init__(parent)
        self.setText("")
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setStyleSheet("QCheckBox { background: transparent; }")
        # 点击交给表格处理（整格都能点），自己不吃鼠标事件，
        # 否则只有这 22 px 的小方块能点中，行高 24 px 时几乎点不到。
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def sizeHint(self):  # noqa: N802 - Qt 命名
        return QSize(self.width(), self.height())

    def paintEvent(self, _event):  # noqa: N802 - Qt 命名
        box = self.BOX
        left = (self.width() - box) / 2
        top = (self.height() - box) / 2
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(QPen(QColor("#8a8f98" if self.isEnabled() else "#c9ccd1"), 1.2))
        painter.setBrush(QColor("#ffffff"))
        painter.drawRoundedRect(QRectF(left + 0.5, top + 0.5, box - 1, box - 1), 3, 3)
        if self.isChecked():
            pen = QPen(QColor("#1f1f1f"), 2.0)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(pen)
            painter.drawLine(QPointF(left + 3.6, top + box * 0.55),
                             QPointF(left + box * 0.42, top + box - 4.0))
            painter.drawLine(QPointF(left + box * 0.42, top + box - 4.0),
                             QPointF(left + box - 3.4, top + 4.2))
        painter.end()


TYPE_LABELS = {
    "import": "导入",
    "merge": "合并",
    "upload": "上传",
    "backup": "备份",
    "scan_cloud": "扫描云端",
    "device_sync": "同步设备共享",
    "version_update": "版本更新",
    "baidu_share": "百度分享下载",
}


def state_label(state: str) -> str:
    """把数据库里的 location.state 翻成人话，别在界面上直接甩英文。"""
    return {
        "verified": "已校验",
        "pending": "待上传",
        "failed": "失败",
        "cleanup_ready": "待清理",
        "stale": "旧名副本（可删）",
        "trashed": "回收站",
        "local": "本地",
    }.get(state or "", state or "-")


# 状态三档：到位打符号；异常统一 !；其余留空（未到位）。
BAD_STATES = {"failed", "cleanup_ready", "stale", "trashed"}


def _status_slot(state: str, symbol: str) -> str:
    if state == "verified":
        return symbol
    if state in BAD_STATES:
        return "!"
    return ""


def make_table(headers: list[str], widths: list[int] | None = None, table_cls=QTableWidget) -> QTableWidget:
    table = table_cls(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.horizontalHeader().setStretchLastSection(True)
    # 按像素滚，几千本书时滚动条位置不会一格一格跳
    table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
    if widths:
        for index, width in enumerate(widths):
            table.setColumnWidth(index, width)
    return table


def fill_row(table: QTableWidget, row: int, values: list, payload=None, tip: bool = True) -> None:
    for col, value in enumerate(values):
        item = QTableWidgetItem("" if value is None else str(value))
        if col == 0 and payload is not None:
            item.setData(Qt.UserRole, payload)
        if tip:
            item.setToolTip(str(value) if value is not None else "")
        table.setItem(row, col, item)


def open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


class PasswordOrderTable(QTableWidget):
    """密码库表格：支持拖拽整块排序，松手后把新顺序写回数据库。"""

    order_changed = Signal(list)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._dragging = False

    def startDrag(self, supported_actions) -> None:  # noqa: N802 (Qt 命名)
        self._dragging = True
        try:
            super().startDrag(supported_actions)
        finally:
            self._dragging = False

    def dropEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        rows = sorted({index.row() for index in self.selectedIndexes()})
        if not rows:
            event.ignore()
            return
        ids = [self.item(row, 0).data(Qt.UserRole) for row in range(self.rowCount())]
        if any(payload is None for payload in ids):
            event.ignore()
            return
        target = self.indexAt(event.position().toPoint()).row()
        if target < 0:
            target = self.rowCount()
        elif self.dropIndicatorPosition() == QAbstractItemView.BelowItem:
            target += 1
        selected = [ids[row] for row in rows]
        rest = [payload for row, payload in enumerate(ids) if row not in rows]
        insert_at = max(0, min(len(rest), target - sum(1 for row in rows if row < target)))
        new_ids = rest[:insert_at] + selected + rest[insert_at:]
        event.setDropAction(Qt.MoveAction)
        event.accept()
        self._dragging = False
        self.order_changed.emit(new_ids)


class BasePage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(14, 12, 14, 12)
        self.root.setSpacing(10)

    def refresh(self) -> None:  # 由主窗口定时调用
        pass

    def ensure_vault_unlocked(self, reason: str = "这个操作要读取加密保存的密码/凭据。") -> bool:
        """启动不再强制解锁后，真正用到密码库的操作在动手前补一次解锁。"""
        if self.ctx.vault.unlocked:
            return True
        from .dialogs import VaultDialog

        dialog = VaultDialog(self.ctx, self, reason=reason)
        return dialog.exec() == QDialog.Accepted


# ================= 上传体积确认（书库 / 网盘账户两页共用） =================
def primary_speed_kbps(ctx) -> float | None:
    """主网盘上次实测的上行速度，用来把「要传多少秒」说成人话。"""
    try:
        account = ctx.accounts.primary()
        if not account:
            return None
        extra = account.get("extra") or {}
        return float(extra.get("speed_kbps") or 0) or None
    except Exception:  # noqa: BLE001
        return None


def confirm_oversize(parent, ctx, files: list[dict]) -> bool:
    """超过 WebDAV 上限的文件先说明白，让用户自己决定要不要放宽，而不是悄悄跳过。"""
    mode = str(ctx.config.get("upload_backend", "auto") or "auto").lower()
    if mode in ("auto", "cloudreve"):
        # 自动/客户端模式下，大文件走 Cloudreve 挂载盘，不受 WebDAV 网关上限约束。
        return True
    limit_mb = float(ctx.config.get("webdav_max_mb", 1.9))
    limit_bytes = int(limit_mb * 1024 * 1024)
    big = [f for f in files if (f.get("size") or 0) > limit_bytes]
    if not big:
        return True
    biggest = max(int(f.get("size") or 0) for f in big)
    want = math.ceil(biggest / 1024 / 1024 * 10) / 10
    names = "\n".join(
        f"· {f.get('title') or f.get('name')}（{human_size(int(f.get('size') or 0))}）" for f in big[:6]
    )
    speed = primary_speed_kbps(ctx) or 1.0
    est = want * 1024 / speed
    answer = QMessageBox.question(
        parent, "有文件超过单文件上限",
        f"当前上限 {limit_mb:.1f} MB，下面 {len(big)} 个超过了，按原设置会被跳过：\n{names}"
        + ("\n…" if len(big) > 6 else "")
        + f"\n\n要先把上限改成 {want:.1f} MB 再一起传吗？\n"
        f"（该网关每个请求约 30 秒超时，按实测 {speed:.0f} KB/s，{want:.1f} MB 要约 {est:.0f} 秒，"
        "很可能中途被掐断 —— 失败会写清原因，文件仍留在本地）",
        QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
    )
    if answer == QMessageBox.Cancel:
        return False
    if answer == QMessageBox.Yes:
        ctx.config.set("webdav_max_mb", want)
        ctx.config.save()
        return True
    # 选「否」：只传没超的那些
    files[:] = [f for f in files if (f.get("size") or 0) <= limit_bytes]
    if not files:
        QMessageBox.information(parent, "上传", "没有符合当前上限的文件可传。上限可在「设置」里调大。")
        return False
    return True


# ================= 书库 =================
class _OPDSWorker(QThread):
    """后台生成 + 上传 OPDS；不阻塞界面，支持取消。"""

    finished_with = Signal(bool, str, object)
    progress = Signal(int, int, str)

    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            ok, msg, info = self.service.export(
                push=True,
                progress=self.progress.emit,
                cancel=self._cancel.is_set,
            )
        except Exception as exc:  # noqa: BLE001
            ok, msg, info = False, f"OPDS 后台任务异常：{type(exc).__name__}：{exc}", {}
        self.finished_with.emit(ok, msg, info)


class _PublishWorker(QThread):
    """一键发布目录：手机索引 + HTML 索引；不阻塞界面，支持取消。"""

    finished_with = Signal(bool, str, object)
    progress = Signal(int, int, str)

    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            ok, msg, info = self.service.run(
                progress=self.progress.emit,
                cancel=self._cancel.is_set,
            )
        except Exception as exc:  # noqa: BLE001
            ok, msg, info = False, f"发布目录后台任务异常：{type(exc).__name__}：{exc}", {}
        self.finished_with.emit(ok, msg, info)


class LibraryPage(BasePage):
    html_sync_done = Signal(bool, str)
    opds_sync_done = Signal(bool, str, object)
    # 后台读库完成：seq、筛选总数、首页行、计数、归档集合、报错
    _first_page_ready = Signal(int, object, object, object, object, str)
    _dup_scan_ready = Signal(object, str)

    SORTABLE_COLUMNS = {
        0: "title", 1: "author", 2: "completion", 6: "seq",
        4: "chars", 7: "chapters", 5: "size", 9: "created_at", 11: "rating",
    }
    SORT_DESCENDING = {"chars", "chapters", "size", "seq", "created_at"}
    COMPLETION_SHOW = {"已完结": "已完成", "未完结": "进行中", "未知": "未知"}

    # 表头筛选：列 -> (查询 key, 控件类型, 菜单标题, 可选值)
    FILTER_SPECS = {
        0: ("title", "text", "名称"),
        1: ("author", "text", "来源"),
        2: ("completion", "choice", "状态", (
            ("已完成", "已完结"), ("进行中", "未完结"), ("未知", "未知"),
        )),
        3: ("tag", "text", "分类"),
        4: ("chars", "number", "字符"),
        5: ("size", "number", "文件大小", True),
        6: ("seq", "number", "版本"),
        7: ("chapters", "number", "条目"),
        8: ("status", "status", "状态"),
        9: ("created_at", "date", "导入日期"),
        10: ("format", "text", "格式"),
        11: ("rating", "choice", "星级", (
            ("三星重点", "3"), ("两星普通", "2"), ("待删", "1"), ("未评", "0"),
        )),
        12: ("cleaned", "choice", "已洗", (
            ("已洗", "cleaned"), ("未洗", "unclean"),
        )),
    }

    def __init__(self, ctx):
        super().__init__(ctx)
        self._completion_filter = ""
        self._sort_key = "title"
        self._sort_desc = False
        self._seg_buttons: dict[str, QPushButton] = {}
        self._selected_ids: set[str] = set()
        self._column_filters: dict[str, dict] = {}
        self._row_cache: dict[str, dict] = {}
        self._total_filtered = 0
        self._refresh_seq = 0
        self._inflight_sig = None
        self._first_page_ready.connect(self._on_first_page_ready)
        self._dup_scan_ready.connect(self._on_dup_scan_ready)

        head = QHBoxLayout()
        head.setSpacing(12)
        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        title = QLabel("全部资料")
        title.setObjectName("title")
        self.sub_label = QLabel("")
        self.sub_label.setObjectName("pageSub")
        title_box.addWidget(title)
        title_box.addWidget(self.sub_label)
        head.addLayout(title_box)
        head.addStretch(1)

        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索名称或来源")
        self.search.setClearButtonEnabled(True)
        self.search.setToolTip("空格分隔多个关键词，全部命中才显示")
        self.search.setMinimumWidth(260)
        self.search.setMaximumWidth(380)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(280)
        self._search_timer.timeout.connect(lambda: self.refresh(force=True))
        self.search.textChanged.connect(lambda _: self._search_timer.start())
        head.addWidget(self.search, 0, Qt.AlignVCenter)
        self.root.addLayout(head)

        filters = QHBoxLayout()
        filters.setSpacing(8)
        self.segmented = QWidget()
        self.segmented.setObjectName("segmented")
        seg_layout = QHBoxLayout(self.segmented)
        seg_layout.setContentsMargins(2, 2, 2, 2)
        seg_layout.setSpacing(2)
        self._seg_group = QButtonGroup(self)
        self._seg_group.setExclusive(True)
        for label, value in (("全部", ""), ("进行中", "未完结"), ("已完成", "已完结"), ("未知", "未知")):
            btn = QPushButton(label)
            btn.setObjectName("segActive" if value == "" else "segItem")
            btn.setProperty("seg", "true")
            btn.setCheckable(True)
            btn.setChecked(value == "")
            btn.clicked.connect(lambda _=False, v=value: self._set_completion_filter(v))
            self._seg_group.addButton(btn)
            self._seg_buttons[value] = btn
            seg_layout.addWidget(btn)
        filters.addWidget(self.segmented)

        self.filter_archive = QComboBox()
        self.filter_archive.addItem("归档：全部", "")
        self.filter_archive.addItem("未归档", "未归档")
        self.filter_archive.addItem("待归档", "待归档")
        self.filter_archive.addItem("已归档", "已归档")
        self.filter_archive.setMinimumWidth(124)
        self.filter_archive.currentIndexChanged.connect(lambda _: self.refresh(force=True))
        filters.addWidget(self.filter_archive)

        self.filter_tag = QComboBox()
        self.filter_tag.addItem("分类：全部", "")
        self.filter_tag.setToolTip("按识别出的分类筛选。分类由正文「内容标签」行/文件名括号自动识别")
        self.filter_tag.setMinimumWidth(138)
        self.filter_tag.currentIndexChanged.connect(lambda _: self.refresh(force=True))
        filters.addWidget(self.filter_tag)

        filters.addStretch(1)
        tip = QLabel("点列头排序 · 点右侧小箭头筛选 · 双击行编辑")
        tip.setObjectName("hint")
        filters.addWidget(tip)
        self.root.addLayout(filters)

        self.table = LibraryTable(self, self.ctx)
        self._model = VirtualBookModel([], self._book_cells, self)
        self._model.pageLoaded.connect(self._on_page_loaded)
        self.table.setModel(self._model)
        self.table.selectionModel().selectionChanged.connect(self._on_selection_changed)
        self.table.doubleClicked.connect(self._edit_book_info)
        self._delegate = LibraryDelegate(self.table)
        self.table.setItemDelegate(self._delegate)
        self.table.horizontalHeader().sectionClicked.connect(self._on_header_clicked)
        self.table.horizontalHeader().filterClicked.connect(self._on_header_filter_clicked)
        self.table.headerRebuilt.connect(self._on_header_rebuilt)
        self.table.select_all_requested.connect(self._select_all_prompt)
        self.table.select_all_filtered_requested.connect(self._select_all_filtered)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._book_context_menu)
        self._update_header_labels()
        self.table.load_column_layout()
        self.root.addWidget(self.table, 1)

        self.action_bar = LibraryActionBar(self.ctx, build_default_actions(self), self)
        self.edit_btn = self.action_bar.button("edit")
        self.clean_sync_btn = self.action_bar.button("clean_sync")
        self.root.addWidget(self.action_bar)
        self._sync_edit_btn()

        status_row = QHBoxLayout()
        status_row.setSpacing(10)
        self.count_label = QLabel("")
        self.count_label.setObjectName("hint")
        self.count_label.setMinimumWidth(0)
        self._count_base = ""
        status_row.addWidget(self.count_label)
        self.select_all_btn = QPushButton("全选结果")
        self.select_all_btn.setFlat(True)
        self.select_all_btn.setToolTip(
            "选中当前搜索/筛选下的全部书；只高亮当前页，不会卡"
        )
        self.select_all_btn.clicked.connect(self._select_all_filtered)
        status_row.addWidget(self.select_all_btn)
        self.audit_btn = QPushButton("同步体检")
        self.audit_btn.setFlat(True)
        self.audit_btn.setToolTip(
            "逐本直连云端核对今天变动的书：本地当前版是否存在、云端文件是否在、"
            "大小是否一致、有没有 0 字节；报告写到 Database\\sync_audit_report.json"
        )
        self.audit_btn.clicked.connect(self._run_sync_audit)
        status_row.addWidget(self.audit_btn)
        status_row.addStretch(1)
        status_hint = QLabel(
            "双击行编辑 · 点列头排序 · Ctrl+A 全选筛选结果"
        )
        status_hint.setObjectName("hint")
        status_row.addWidget(status_hint)
        self.root.addLayout(status_row)

        self._last_refresh = 0.0
        self._reload_tag_filter()
        # 归档/云端/备份已并入第 8 列「同步」符号列，无独立备份列可隐藏。
        # setColumnHidden 也会走 sectionResized，别让它被当成「用户拖过列宽」而锁死比例分列
        self.table.reset_fit()
        self.html_sync_done.connect(self._on_html_sync_done)
        self.opds_sync_done.connect(self._on_opds_sync_done)

    def _set_completion_filter(self, value: str) -> None:
        self._completion_filter = value
        for key, btn in self._seg_buttons.items():
            btn.setChecked(key == value)
            btn.setObjectName("segActive" if key == value else "segItem")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.refresh(force=True)

    def _run_sync_audit(self) -> None:
        worker = getattr(self, "_audit_worker", None)
        if worker is not None and worker.isRunning():
            return
        self.audit_btn.setEnabled(False)
        self.audit_btn.setText("体检中…")
        dialog = QProgressDialog("正在核对今天变动的书…", "", 0, 0, self)
        dialog.setWindowTitle("同步体检")
        dialog.setWindowModality(Qt.WindowModal)
        dialog.setCancelButton(None)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.show()
        self._audit_progress = dialog

        def work(progress):
            from ..modules.sync_audit import audit_and_repair
            return audit_and_repair(self.ctx, days=1, progress=progress)

        worker = _BulkDeliveryWorker(work, self)
        self._audit_worker = worker
        worker.progress.connect(self._on_sync_audit_progress)
        worker.finished_with.connect(self._on_sync_audit_done)
        worker.start()

    def _on_sync_audit_progress(self, done: int, total: int, message: str) -> None:
        dialog = getattr(self, "_audit_progress", None)
        if dialog is None:
            return
        dialog.setLabelText(message)
        if total and total > 0:
            dialog.setMaximum(total)
            dialog.setValue(min(done, total))

    def _on_sync_audit_done(self, ok: bool, message: str, result: object) -> None:
        self.audit_btn.setEnabled(True)
        self.audit_btn.setText("同步体检")
        dialog = getattr(self, "_audit_progress", None)
        if dialog is not None:
            dialog.close()
            dialog.deleteLater()
            self._audit_progress = None
        if not ok or not isinstance(result, dict):
            QMessageBox.warning(self, "同步体检", message or "体检失败")
            return
        labels = {
            "local_missing": "本地文件不存在",
            "local_size": "本地大小不符",
            "cloud_missing": "云端缺文件",
            "cloud_unverified": "云端记录未校验",
            "cloud_size": "云端大小不符",
            "cloud_stat_failed": "云端读取失败",
            "zero_byte": "0 字节",
            "cloud_extra_copy": "云端同书多份正本",
            "stale_cloud_record": "旧名/过期云端记录",
        }
        by_kind = result.get("by_kind") or {}
        lines = [f"核对 {result.get('checked', 0)} 本，"
                 f"异常 {len(result.get('anomalies') or [])} 条"
                 f"，自动重传修复 {result.get('repaired', 0)} 个"]
        if result.get("reclaimed"):
            lines.append(f"自动转正旧名副本 {result.get('reclaimed')} 条"
                         "（文件名与云端 SHA 都与库内一致）")
        if result.get("repair_failed"):
            lines.append(f"重传仍失败 {result.get('repair_failed')} 个（见报告）")
        for kind, count in by_kind.items():
            lines.append(f"· {labels.get(kind, kind)} {count}")
        anomalies = result.get("anomalies") or []
        if anomalies:
            lines.append("")
            lines.append("前 10 条：")
            for item in anomalies[:10]:
                lines.append(f"《{item.get('title') or '?'}》：{item.get('detail') or ''}")
        lines.append("")
        lines.append(f"完整报告：{result.get('report_path') or ''}")
        QMessageBox.information(self, "同步体检", "\n".join(lines))

    def _update_header_labels(self) -> None:
        base = {
            0: "名称", 1: "来源", 2: "完结", 3: "分类", 4: "字符", 5: "文件大小",
            6: "版本", 7: "条目", 8: "同步", 9: "导入日期", 10: "格式",
            11: "星级", 12: "已洗",
        }
        labels = []
        for col in range(13):
            text = base[col]
            key = self.SORTABLE_COLUMNS.get(col)
            if key == self._sort_key:
                text += " ↓" if self._sort_desc else " ↑"
            labels.append(text)
        self.table.set_header_texts(labels)

    def _on_header_rebuilt(self, header) -> None:
        # 恢复默认布局时表头被重建，重连排序/筛选信号。
        header.sectionClicked.connect(self._on_header_clicked)
        header.filterClicked.connect(self._on_header_filter_clicked)

    def _on_header_clicked(self, column: int) -> None:
        key = self.SORTABLE_COLUMNS.get(column)
        if not key:
            return
        if key == self._sort_key:
            self._sort_desc = not self._sort_desc
        else:
            self._sort_key = key
            self._sort_desc = key in self.SORT_DESCENDING
        self._update_header_labels()
        self.refresh(force=True)

    def _on_header_filter_clicked(self, column: int, global_pos) -> None:
        spec = self.FILTER_SPECS.get(column)
        if not spec:
            return
        key, kind, title = spec[:3]
        unit = bool(spec[3]) if len(spec) > 3 else False
        current = self._column_filters.get(key) or {}
        if kind == "status":
            self._show_status_filter(global_pos)
        elif kind == "choice":
            self._show_choice_filter(key, title, spec[3], current, global_pos)
        elif kind == "number":
            self._ask_number_filter(key, title, unit, current)
        elif kind == "date":
            self._ask_date_filter(key, title, current)
        else:
            self._ask_text_filter(key, title, current, global_pos)

    def _set_column_filter(self, key: str, spec: dict | None) -> None:
        if spec:
            self._column_filters[key] = spec
        else:
            self._column_filters.pop(key, None)
        active = {
            col for col, item in self.FILTER_SPECS.items()
            if item[0] in self._column_filters
        }
        self.table.set_filter_columns(active)
        self.refresh(force=True)

    def _show_status_filter(self, global_pos) -> None:
        """状态合并列：归档 / 云端 / 备份三段，各按三档筛选。"""
        menu = QMenu(self)

        def _group(title, key, choices):
            sub = menu.addMenu(title)
            cur = self._column_filters.get(key) or {}
            cur_val = cur.get("values", [None])[0] if cur.get("op") == "in" else None
            all_act = sub.addAction("全部")
            all_act.setCheckable(True)
            all_act.setChecked(cur_val is None)
            all_act.triggered.connect(lambda _=False: self._set_column_filter(key, None))
            sub.addSeparator()
            for label, value in choices:
                act = sub.addAction(label)
                act.setCheckable(True)
                act.setChecked(cur_val == value)
                act.triggered.connect(
                    lambda _=False, v=value: self._set_column_filter(
                        key, {"op": "in", "values": [v]}
                    )
                )

        _group("归档", "archive", (
            ("已归档", "已归档"), ("未归档", "未归档"), ("待归档", "待归档"),
        ))
        _group("云端", "cloud", (
            ("到位", "verified"), ("未到位", "empty"), ("异常", "bad"),
        ))
        _group("备份", "backup", (
            ("到位", "verified"), ("未到位", "empty"), ("异常", "bad"),
        ))
        menu.exec(global_pos)

    def _show_choice_filter(self, key: str, title: str, choices, current: dict, global_pos) -> None:
        menu = QMenu(self)
        all_action = menu.addAction("全部（清除本列筛选）")
        all_action.setCheckable(True)
        vals = current.get("values") or []
        only = vals[0] if current.get("op") == "in" and len(vals) == 1 else None
        all_action.setChecked(not only)
        all_action.triggered.connect(lambda _checked=False: self._set_column_filter(key, None))
        menu.addSeparator()
        for label, value in choices:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(only == value)
            action.triggered.connect(
                lambda _checked=False, v=value: self._set_column_filter(
                    key, {"op": "in", "values": [v]}
                )
            )
        menu.exec(global_pos)

    def _ask_text_filter(self, key: str, title: str, current: dict, global_pos) -> None:
        menu = QMenu(self)
        if key == "tag":
            none_action = menu.addAction("只看未识别分类")
            none_action.setCheckable(True)
            none_action.setChecked(current.get("op") == "none")
            none_action.triggered.connect(
                lambda _checked=False: self._set_column_filter(key, {"op": "none"})
            )
            menu.addSeparator()
        action = menu.addAction(f"包含{title}…" if key != "tag" else "包含分类…")
        action.triggered.connect(lambda: self._run_text_filter(key, title, current))
        if current:
            clear = menu.addAction("清除本列筛选")
            clear.triggered.connect(lambda: self._set_column_filter(key, None))
        menu.exec(global_pos)

    def _run_text_filter(self, key: str, title: str, current: dict) -> None:
        old = current.get("value", "") if current.get("op") in ("contains", "equals", "not_contains") else ""
        text, ok = QInputDialog.getText(
            self, f"筛选 · {title}",
            "输入关键字即为包含；前面加 = 是精确匹配，加 ! 是排除。\n留空并确定可清除本列筛选。",
            text=old,
        )
        if not ok:
            return
        value = text.strip()
        if not value:
            self._set_column_filter(key, None)
            return
        if value.startswith("="):
            spec = {"op": "equals", "value": value[1:].strip()}
        elif value.startswith("!"):
            spec = {"op": "not_contains", "value": value[1:].strip()}
        else:
            spec = {"op": "contains", "value": value}
        if not spec.get("value"):
            self._set_column_filter(key, None)
            return
        self._set_column_filter(key, spec)

    def _ask_number_filter(self, key: str, title: str, unit: bool, current: dict) -> None:
        old = ""
        if current.get("op") == "range":
            low, high = current.get("min"), current.get("max")
            prefix = "v" if key == "seq" else ""
            if low is not None and high is not None:
                old = prefix + (human_size(low) if unit else str(low))
                if high != low:
                    old += " - " + prefix + (human_size(high) if unit else str(high))
            elif low is not None:
                old = ">=" + prefix + (human_size(low) if unit else str(low))
            elif high is not None:
                old = "<=" + prefix + (human_size(high) if unit else str(high))
        hint = "范围：1、1-100、>=10、<=50；留空并确定可清除。"
        if key == "seq":
            hint = "版本按数字填：5、5-10、>=5；留空并确定可清除。"
        if unit:
            hint += "\n可带单位：1.5MB、>=500KB。"
        text, ok = QInputDialog.getText(self, f"筛选 · {title}", hint, text=old)
        if not ok:
            return
        text = text.strip()
        if not text:
            self._set_column_filter(key, None)
            return
        if key == "seq":
            text = text.replace("v", "").replace("V", "")
        spec = self._parse_range_filter(text, unit)
        if spec is None:
            QMessageBox.warning(self, "筛选条件", "没看懂这个范围。可以写 1000、1000-5000、>=100，大小可写 1.5MB。")
            return
        self._set_column_filter(key, spec)

    def _ask_date_filter(self, key: str, title: str, current: dict) -> None:
        old = ""
        if current.get("op") == "range":
            low, high = current.get("min"), current.get("max")
            if low and high and low != high:
                old = f"{low} - {high}"
            elif low:
                old = f">={low}"
            elif high:
                old = f"<={high}"
        hint = ("按日期筛选导入时间：2026-12-11 - 2026-12-12；"
                "只填一头写 >=2026-12-11 或 <=2026-12-12；留空并确定可清除。")
        text, ok = QInputDialog.getText(self, f"筛选 · {title}", hint, text=old)
        if not ok:
            return
        text = text.strip()
        if not text:
            self._set_column_filter(key, None)
            return
        spec = self._parse_date_range(text)
        if spec is None:
            QMessageBox.warning(
                self, "筛选条件",
                "没看懂日期格式。用 2026-12-11 - 2026-12-12，或 >=2026-12-11、<=2026-12-12。")
            return
        self._set_column_filter(key, spec)

    @staticmethod
    def _parse_date_range(text: str) -> dict | None:
        token = text.strip()
        norm = token.replace("/", "-").replace(".", "-")
        raw = re.findall(r"\d{4}-\d{1,2}-\d{1,2}", norm)
        parsed: list[str] = []
        for day in raw:
            try:
                parsed.append(datetime.strptime(day, "%Y-%m-%d").date().isoformat())
            except ValueError:
                return None
        if not parsed:
            return None
        spec: dict = {"op": "range"}
        if token.startswith(">=") or token.startswith(">"):
            spec["min"] = parsed[0]
        elif token.startswith("<=") or token.startswith("<"):
            spec["max"] = parsed[0]
        elif len(parsed) == 1:
            spec["min"] = spec["max"] = parsed[0]
        else:
            if parsed[0] > parsed[1]:
                return None
            spec["min"], spec["max"] = parsed[0], parsed[1]
        return spec

    @staticmethod
    def _parse_range_filter(text: str, unit: bool) -> dict | None:
        def number(token: str) -> int | None:
            token = token.strip().replace(",", "").lower()
            match = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*(b|kb|mb|gb|k|m|g)?$", token)
            if not match:
                return None
            value = float(match.group(1))
            suffix = match.group(2)
            if suffix:
                if not unit:
                    return None
                value *= {"b": 1, "kb": 1024, "mb": 1024 ** 2, "gb": 1024 ** 3,
                          "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}[suffix]
            return int(value)

        text = text.strip()
        low = high = None
        if text.startswith(">="):
            low = number(text[2:])
        elif text.startswith("<="):
            high = number(text[2:])
        elif text.startswith(">"):
            low = number(text[1:])
            if low is not None and not unit:
                low += 1
        elif text.startswith("<"):
            high = number(text[1:])
            if high is not None and not unit:
                high -= 1
        elif "-" in text:
            parts = text.split("-", 1)
            low, high = number(parts[0]), number(parts[1])
        else:
            low = high = number(text)
        if low is None and high is None:
            return None
        if low is not None and high is not None and low > high:
            low, high = high, low
        result = {"op": "range"}
        if low is not None:
            result["min"] = low
        if high is not None:
            result["max"] = high
        return result

    def _reload_tag_filter(self) -> None:
        """分类下拉：按体系顺序列出「分类（项数）」，保留当前选中项。"""
        if not hasattr(self, "filter_tag"):
            return
        current = self.filter_tag.currentData()
        try:
            counts = self.ctx.library.tag_counts()
        except Exception:  # noqa: BLE001
            counts = []
        self.filter_tag.blockSignals(True)
        self.filter_tag.clear()
        self.filter_tag.addItem("分类：全部", "")
        self.filter_tag.addItem("分类：未识别", "__none__")
        for tag, n in counts:
            self.filter_tag.addItem(f"{tag}（{n}）", tag)
        if current:
            index = self.filter_tag.findData(current)
            if index >= 0:
                self.filter_tag.setCurrentIndex(index)
        self.filter_tag.blockSignals(False)

    def _retag(self) -> None:
        ids = self._selected_book_ids()
        scope = f"选中的 {len(ids)} 本" if ids else "全库在用书籍"
        answer = QMessageBox.question(
            self, "识别标签 / 简介",
            f"要对{scope}重新识别标签和简介？\n\n"
            "· 标签会按正文「内容标签」行 + 原始文件名重新生成，手工改过的标签会被覆盖\n"
            "· 简介只补还没有简介的书，已有内容不动\n"
            "· 一万本大约几秒到十几秒",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        progress = QProgressDialog("正在识别标签与简介…", "取消", 0, 100, self)
        progress.setWindowTitle("识别标签 / 简介")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        cancelled = {"v": False}
        progress.canceled.connect(lambda: cancelled.update(v=True))

        def on_progress(done: int, total: int) -> None:
            if total:
                progress.setMaximum(total)
                progress.setValue(done)
                QApplication.processEvents()

        try:
            result = self.ctx.library.retag_books(
                ids or None, progress=on_progress, should_stop=lambda: cancelled["v"]
            )
        except Exception as exc:  # noqa: BLE001
            progress.close()
            QMessageBox.warning(self, "识别失败", str(exc))
            return
        progress.close()
        self._reload_tag_filter()
        self.refresh(force=True)
        QMessageBox.information(
            self, "识别完成",
            f"共 {result['total']} 本：{result['tagged']} 本识别到标签，"
            f"{result['summary']} 本有简介。",
        )

    def _intro_preview_action(self) -> None:
        """扫描带脏广告的简介，回文件开头重抽，弹出对照表勾选后覆盖写回。"""
        answer = QMessageBox.question(
            self, "重刷简介",
            "将扫描简介里还带广告句/站点统计/谐音群号的书，回文件开头重新抽一份简介做对照。\n\n"
            "· 弹出对照表后勾选要覆盖的书，确认才写回数据库\n"
            "· 取不到文件、新旧相同、重抽仍带广告的不会覆盖\n"
            "· 纯云端副本无法重抽\n\n继续？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        if getattr(self, "_intro_preview_worker", None) is not None \
                and self._intro_preview_worker.isRunning():
            return

        progress = QProgressDialog("正在重抽简介样本…", "取消", 0, 100, self)
        progress.setWindowTitle("重刷简介")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)

        def fn(emit):
            return self.ctx.intro_clean.preview()

        worker = _BulkDeliveryWorker(fn, self)
        self._intro_preview_worker = worker

        def on_done(ok: bool, message: str, result: object) -> None:
            progress.close()
            if not ok:
                QMessageBox.warning(self, "简介预览失败", message)
                return
            self._render_intro_preview(dict(result or {}))

        worker.finished_with.connect(on_done)
        worker.start()

    def _render_intro_preview(self, r: dict) -> None:
        samples = r.get("samples") or []
        if not samples:
            QMessageBox.information(self, "重刷简介", "没有发现还带广告的简介。")
            return

        dlg = _IntroReviewDialog(self, samples)
        if not dlg.exec():
            return
        ids = dlg.selected_ids()
        if not ids:
            return

        if getattr(self, "_intro_apply_worker", None) is not None \
                and self._intro_apply_worker.isRunning():
            return
        progress = QProgressDialog("正在按勾选覆盖简介…", "取消", 0, 100, self)
        progress.setWindowTitle("覆盖简介")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)

        def fn(emit):
            return self.ctx.intro_clean.apply_selected(
                ids, progress=lambda p, _t, msg: emit(p, 0, msg))

        worker = _BulkDeliveryWorker(fn, self)
        self._intro_apply_worker = worker

        def on_done(ok: bool, message: str, result: object) -> None:
            progress.close()
            if not ok:
                QMessageBox.warning(self, "覆盖简介失败", message)
                return
            stats = dict(result or {})
            QMessageBox.information(
                self, "简介覆盖完成",
                f"已覆盖 {stats.get('applied', 0)} 本；"
                f"跳过 {stats.get('skipped', 0)} 本（无变化 / 取不到文件 / 仍带广告）。")
            self.refresh(force=True)

        worker.finished_with.connect(on_done)
        worker.start()

    def refresh(self, force: bool = False) -> None:
        """只刷新查询和可见页，不再把全库建成 QTableWidgetItem。

        每 2 秒轮询时先比查询指纹；数据没变就什么都不做。变了才重置模型，
        模型按 200 行一页向 SQL 要数据，滚动到哪页才查哪页。
        """
        import time as _time

        now = _time.monotonic()
        if not force and self._row_cache and now - self._last_refresh < 2.5:
            return
        self._last_refresh = now

        archived_ids: set[str] = set()
        try:
            # 归档集合可能有一两万本，冷读要 200 多毫秒；只拿索引指纹做签名，
            # 真正的集合交给后台线程去读。
            archived_stamp = self.ctx.archive.archived_stamp()
        except Exception:  # noqa: BLE001
            archived_stamp = ()
        search_text = self.search.text().strip()
        filters = {
            "completion": self._completion_filter,
            "archive": self.filter_archive.currentData(),
            "tag": self.filter_tag.currentData(),
            "columns": dict(self._column_filters),
        }
        try:
            stamp = self.ctx.library._db_stamp()
        except Exception:  # noqa: BLE001
            stamp = ()
        query_sig = (
            search_text, self._sort_key, self._sort_desc,
            filters["completion"], filters["archive"], filters["tag"],
            repr(filters["columns"]),
            archived_stamp, stamp,
        )
        if not force and query_sig == getattr(self, "_query_sig", None) and self._row_cache:
            return
        if query_sig == self._inflight_sig:
            return
        self._query_sig = query_sig
        self._inflight_sig = query_sig
        self._refresh_seq += 1
        seq = self._refresh_seq
        self._refresh_args = (search_text, self._sort_key, self._sort_desc, dict(filters))
        # 首页读库（含云端状态临时表、200 行装配）放到后台线程：
        # 数据量再大、网盘再慢，也只是这一页晚一拍出来，界面不会卡住。
        args = (
            search_text, self._sort_key, dict(filters), self._sort_desc, seq,
        )
        threading.Thread(target=self._refresh_worker, args=args, daemon=True).start()

    def _refresh_worker(self, search_text, sort_key, filters, sort_desc, seq):
        error = ""
        total_filtered, rows, counts, archived_ids = 0, [], {}, set()
        try:
            archived_ids = self.ctx.archive.archived_book_ids()
            total_filtered, rows = self.ctx.library.list_books_page(
                search_text, sort_key, filters, sort_desc,
                0, VirtualBookModel.PAGE_SIZE, archived_ids,
            )
            counts = self.ctx.library.counts()
        except Exception as exc:  # noqa: BLE001
            error = str(exc)
        self._first_page_ready.emit(seq, total_filtered, rows, counts, archived_ids, error)

    def _on_first_page_ready(self, seq, total_filtered, rows, counts, archived_ids, error):
        if seq != self._refresh_seq:
            return  # 已经有更新的一次刷新在路上，这批过期数据直接丢掉
        self._inflight_sig = None
        if error:
            QMessageBox.warning(self, "书库刷新失败", error)
            return
        self._archived_ids = archived_ids
        selected = set(self._selected_ids)
        vscroll = self.table.verticalScrollBar().value()
        self._total_filtered = total_filtered
        dispatched_search, dispatched_sort, dispatched_desc, dispatched_filters = self._refresh_args
        self._query_args = (
            dispatched_search, dispatched_sort, dispatched_desc,
            dispatched_filters, set(self._archived_ids),
        )
        self._row_cache = {row["book_id"]: row for row in rows}
        self._model.set_source(self._load_page, total_filtered, rows)
        self._selected_ids = selected
        self.table.verticalScrollBar().setValue(vscroll)
        self._apply_visible_selection()

        total = counts.get("in_library", total_filtered)
        pending_count = counts.get("pending", 0)
        search_text = dispatched_search
        filters = dispatched_filters
        filtered = bool(
            search_text or filters["completion"] or filters["archive"]
            or filters["tag"] or filters["columns"]
        )
        note = f"共 {total:,} 项"
        if filtered:
            note += f" · 筛选后 {total_filtered:,} 项"
        self._count_base = note
        if self.count_label.text() != note:
            self.count_label.setText(note)
        sub = f"{total:,} 项"
        if pending_count:
            sub += f" · {pending_count:,} 项待整理"
        if self.sub_label.text() != sub:
            self.sub_label.setText(sub)
        self._sync_edit_btn()

    def _current_filters(self) -> dict:
        return {
            "completion": self._completion_filter,
            "archive": self.filter_archive.currentData(),
            "tag": self.filter_tag.currentData(),
            "columns": dict(self._column_filters),
        }

    def _load_page(self, offset: int, limit: int) -> list[dict]:
        search, sort_key, sort_desc, filters, archived = self._query_args
        total, rows = self.ctx.library.list_books_page(
            search, sort_key, filters, sort_desc, offset, limit, archived,
            known_total=self._total_filtered or None,
        )
        return rows

    def _book_cells(self, row: dict) -> tuple[list[str], list[str], dict]:
        """把一条书库记录变成 13 列文字、tooltip、对齐。供虚拟模型按需调用。"""
        size_text = human_size(row["size"]) if row.get("size") else "—"
        size_tip = "本地文件缺失（只能看同步记录）" if row.get("local_missing") else size_text
        archive_text = row.get("archive") or "未归档"
        archive_tip = (
            f"已在 {row.get('archive_name')}" if row.get("archive") == "已归档" and row.get("archive_name")
            else archive_text
        )
        # 状态合成列：归档◉ / 云端◈ / 备份▣，到位才显示，异常 !，未到位留空。
        arch_slot = "◉" if row.get("archive") == "已归档" else ""
        cloud_slot = _status_slot(row.get("cloud"), "◈")
        backup_slot = _status_slot(row.get("backup"), "▣")
        status_text = " ".join(x for x in (arch_slot, cloud_slot, backup_slot) if x)
        status_tip = "　".join((
            f"归档：{archive_tip}",
            f"云端：{state_label(row.get('cloud'))}",
            f"备份：{state_label(row.get('backup'))}",
        ))
        seq_text = f"v{row['update_seq']}" if row.get("update_seq") else "—"
        completion_text = self.COMPLETION_SHOW.get(row["completion"], row["completion"] or "未知")
        rating = int(row.get("rating") or 0)
        rating_text = {3: "★★★", 2: "★★", 1: "!"}.get(rating, "")
        rating_label = {3: "三星重点", 2: "两星普通", 1: "待删"}.get(rating, "未评")
        rating_tip = rating_label + (f"：{row.get('rating_reason')}" if row.get("rating_reason") else "")
        cleaned_text = "✓" if row.get("body_cleaned") else ""
        cleaned_tip = "正文广告/引流已清洗" if row.get("body_cleaned") else "尚未清洗正文广告"
        summary = (row.get("summary") or "").strip()
        tip_title = summary or row.get("title") or ""
        created = row.get("created_at")
        if hasattr(created, "strftime"):
            date_text = created.strftime("%Y-%m-%d")
            date_tip = f"导入时间：{created.strftime('%Y-%m-%d %H:%M:%S')}"
        else:
            raw = str(created or "").strip()
            date_text = raw[:10] if raw else "—"
            date_tip = f"导入时间：{raw}" if raw else "没有记录导入时间"
        values = [
            row["title"], row["author"] or "（未知）", completion_text,
            (row.get("tag_text") or "—")[:40],
            f"{row['chars']:,}", size_text, seq_text, row["chapters"],
            status_text, date_text, row["formats"], rating_text, cleaned_text,
        ]
        tips = [
            tip_title, row.get("author") or "", completion_text,
            row.get("tag_text") or "还没有识别到分类",
            f"{row['chars']:,}", size_tip,
            "版本记录：导入时按名称里的版本号记录，可手动改" if not row.get("pending_seq")
            else f"还有一版 v{row['pending_seq']} 没定，双击「编辑信息」或在导入弹窗里选",
            str(row["chapters"]), status_tip, date_tip,
            row["formats"], rating_tip, cleaned_tip,
        ]
        aligns = {}
        for col in (2, 6, 8, 9, 10, 11, 12):
            aligns[col] = Qt.AlignCenter | Qt.AlignVCenter
        for col in (4, 5, 7):
            aligns[col] = Qt.AlignRight | Qt.AlignVCenter
        return values, tips, aligns

    @staticmethod
    def _row_key(row: dict) -> tuple:
        return (row.get("book_id"), row.get("title"), row.get("author"))

    # ---------- 合并 ----------
    def _merge(self) -> None:
        book_id = self._current_book()
        if not book_id:
            QMessageBox.information(self, "合并", "请先在列表里选择一本书。")
            return
        rows = self.ctx.merge.candidates(book_id)
        if len(rows) < 2:
            QMessageBox.information(self, "合并", "这本书目前只有一份内容，没有多卷或番外可合并。")
            return
        if not any(row["available"] for row in rows):
            reasons = "\n".join(f"· {row['label']}：{row['reason']}" for row in rows[:6])
            QMessageBox.warning(self, "无法合并", "这本书的文件都读不出正文：\n" + reasons)
            return
        dialog = MergeDialog(self.ctx, book_id, self)
        if dialog.exec() == QDialog.Accepted:
            QMessageBox.information(
                self, "已加入合并队列",
                "可在「任务中心」查看进度；完成后合集会作为本书的独立合集出现在书库，"
                "原单卷记录保持不动。",
            )

    # ---------- 查重 ----------
    def _scan_same_books(self) -> None:
        if getattr(self, "_dup_scan_running", False):
            return
        self._dup_scan_running = True
        QApplication.setOverrideCursor(Qt.WaitCursor)
        # 全库扫描要读三万多本并做书名归一化，放后台跑，界面不会「未响应」。
        threading.Thread(target=self._dup_scan_worker, daemon=True).start()

    def _dup_scan_worker(self) -> None:
        groups, error = [], ""
        try:
            groups = self.ctx.library.scan_same_books()
        except Exception as exc:  # noqa: BLE001
            error = str(exc)
        self._dup_scan_ready.emit(groups, error)

    def _on_dup_scan_ready(self, groups, error) -> None:
        QApplication.restoreOverrideCursor()
        self._dup_scan_running = False
        if error:
            QMessageBox.warning(self, "查重失败", error)
            return
        if not groups:
            QMessageBox.information(self, "查重", "没有扫到书名主体相同的书。")
            return
        dialog = SameBookDialog(groups, self)
        if dialog.exec() != QDialog.Accepted:
            return
        if getattr(dialog, "mark_distinct", False):
            ids = dialog.marked_book_ids()
            if not ids:
                return
            result = self.ctx.library.confirm_distinct(ids)
            self.refresh(force=True)
            QMessageBox.information(
                self, "已标记为不同书",
                f"已记下 {result['pairs']} 对「同名不同书」，共 {len(result['books'])} 本。\n"
                "以后查重扫描不会再把这组凑到一起；书库里这些书保持原样。",
            )
            return
        ids = dialog.selected_book_ids()
        if not ids:
            return
        sent = self.ctx.library.send_to_pending(ids)
        self.refresh(force=True)
        QMessageBox.information(
            self, "已放入待确认",
            f"已把 {sent} 本退回待确认中心（文件没有移动）。\n"
            "去「待确认中心」的「疑似重复」分类里改书名/作者、确认入库，或把多余的移入回收站。",
        )

    # ---------- 按文件名重新识别 ----------
    def _reidentify(self) -> None:
        ids = self._selected_book_ids()
        if not ids:
            QMessageBox.information(self, "重新识别", "先在列表里选中要重识别的书（Ctrl/Shift 可多选）。")
            return
        rows = []
        errors = []
        for book_id in ids:
            try:
                row = self.ctx.library.reidentify(book_id)
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc))
                continue
            if row and row["changed"]:
                rows.append(row)
        if not rows:
            text = f"这 {len(ids)} 本按现在的规则已经识别正确，没有需要改的。"
            if errors:
                text += "\n出错：" + "；".join(errors[:4])
            QMessageBox.information(self, "重新识别", text)
            return

        dialog = ReidentifyDialog(rows, self)
        if dialog.exec() != QDialog.Accepted:
            return
        targets = dialog.selected_values()
        done, renamed, failed = 0, 0, list(errors)
        for target in targets:
            book_id = target["book_id"]
            try:
                if self.ctx.library.reidentify(
                    book_id, apply=True,
                    title_override=target["title"],
                    author_override=target["author"],
                ):
                    done += 1
                if dialog.rename_local.isChecked():
                    renamed += len(self.ctx.library.rename_current_files(book_id, self.ctx.safety))
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{book_id}：{exc}")
        text = f"已修正 {done} 本。"
        if dialog.rename_local.isChecked():
            text += f"本地文件改名 {renamed} 个。"
        if failed:
            text += f"\n未完成 {len(failed)} 个（列前 4 个）：" + "；".join(failed[:4])
        QMessageBox.information(self, "重新识别", text)
        self.refresh(force=True)

    def _current_book(self) -> str | None:
        index = self.table.currentIndex()
        if not index.isValid():
            return None
        row = self._model.row_object(index.row())
        return row.get("book_id") if row else None

    def _set_completion(self) -> None:
        """把选中的书一起改成已完结/未完结/未知，并自动串联云端归类与归档刷新。"""
        ids = self._selected_book_ids()
        if not ids:
            QMessageBox.information(self, "改完结状态", "先在列表里选中要改的书（Ctrl/Shift 可多选）。")
            return
        picked = self._rows_for_ids(ids, limit=500)
        if not picked:
            return
        current = sorted({row.get("completion") or "未知" for row in picked})
        titles = "、".join(row["title"] for row in picked[:4]) + (" 等" if len(ids) > 4 else "")
        default_index = (
            COMPLETION_LABELS.index(current[0])
            if len(current) == 1 and current[0] in COMPLETION_LABELS
            else 0
        )
        item, ok = QInputDialog.getItem(
            self, "改完结状态",
            f"选中 {len(ids):,} 本：{titles}\n当前状态：{'／'.join(current)}\n\n改成：",
            COMPLETION_LABELS, default_index, False,
        )
        if not ok or not item:
            return
        uploaded = [row["title"] for row in picked if (row.get("cloud") or "-") not in ("-", "")]
        if uploaded:
            answer = QMessageBox.question(
                self, "这些书已经在云端",
                f"{len(uploaded)} 本已上传（{'、'.join(uploaded[:3])}"
                + ("…" if len(uploaded) > 3 else "")
                + "）。\n改完会自动：把云端副本按新状态归位（服务端 MOVE，不重传正文），"
                "并刷新归档包里的条目。\n\n继续改本地状态吗？",
            )
            if answer != QMessageBox.Yes:
                return

        worker = getattr(self, "_completion_sync_worker", None)
        if worker is not None and worker.isRunning():
            QMessageBox.information(self, "改完结状态", "上一批还在处理，稍等再试。")
            return

        progress = QProgressDialog("正在处理…", "取消", 0, 100, self)
        progress.setWindowTitle("批量改完结并同步")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)

        worker = _CompletionSyncWorker(self.ctx, ids, item, self)
        self._completion_sync_worker = worker

        def on_stage(title: str, msg: str) -> None:
            progress.setLabelText(f"【{title}】{msg}")

        def on_progress(index: int, total: int) -> None:
            progress.setMaximum(max(1, total))
            progress.setValue(index)

        def on_done(success: bool, message: str, result: object) -> None:
            progress.close()
            result = result or {}
            done = int(result.get("done") or 0)
            failed = int(result.get("failed") or 0)
            reclassify = result.get("reclassify") or {}
            archive = result.get("archive") or {}
            moved = len(reclassify.get("moved") or [])
            skipped = int(reclassify.get("skipped") or 0)
            re_failed = len(reclassify.get("failed") or [])
            replaced = int(archive.get("replaced") or 0)
            changed = int(archive.get("changed") or 0)

            audit(self.ctx.db, "library", "set_completion",
                  f"把 {done} 本改成「{item}」，云端移动 {moved}，归档回刷 {replaced}",
                  detail="、".join(row["title"] for row in picked[:10]))
            self.refresh(force=True)

            lines = [f"本地：{done} 本已改成「{item}」" + (f"，{failed} 本没改成功" if failed else "")]
            lines.append(f"云端归类：移动 {moved} 本，一致跳过 {skipped} 本"
                         + (f"，失败 {re_failed} 本" if re_failed else ""))
            if archive:
                lines.append(f"归档刷新：回刷 {replaced} 条（核对到 {changed} 条不一致）")
            if archive.get("error"):
                lines.append(f"归档异常：{archive['error']}")
            if re_failed or archive.get("error"):
                QMessageBox.warning(self, "已更新（有部分失败）", "\n".join(lines))
            elif not success:
                QMessageBox.warning(self, "处理失败", f"{message}\n" + "\n".join(lines))
            else:
                QMessageBox.information(self, "已更新", "\n".join(lines))

        worker.stage.connect(on_stage)
        worker.progress.connect(on_progress)
        worker.finished_with.connect(on_done)
        progress.canceled.connect(worker.request_stop)
        worker.start()

    def _scan_completion_by_tail(self) -> None:
        """扫正文结尾判完结：读每本书的最后一小段，勾选后统一改「已完结」。

        选中了书就只扫那几本，没选就扫全库「未完结 + 未知」。
        """
        from .dialogs import CompletionScanDialog

        ids = self._selected_book_ids()
        dialog = CompletionScanDialog(self.ctx, self, book_ids=ids or None)
        if dialog.exec():
            self.refresh(force=True)

    def _book_context_menu(self, pos) -> None:
        ids = self._selected_book_ids()
        menu = QMenu(self)
        rating_menu = menu.addMenu(f"分级打星（{len(ids)} 本）")
        rating_menu.setEnabled(bool(ids))
        rating_actions: dict[object, int] = {}
        for label, value in (
            ("三星重点", 3), ("两星普通", 2), ("清除评星", 0),
        ):
            action = rating_menu.addAction(label)
            rating_actions[action] = value
        menu.addSeparator()
        clean_act = menu.addAction(f"自动清洗并同步（{len(ids)} 本）" if ids else "自动清洗并同步")
        clean_act.setEnabled(bool(ids))
        review_act = menu.addAction(f"精洗复核（{len(ids)} 本）" if ids else "精洗复核")
        review_act.setEnabled(bool(ids))
        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen in rating_actions:
            self._set_rating_action(rating_actions[chosen])
        elif chosen == clean_act:
            self._clean_sync_action()
        elif chosen == review_act:
            self._body_review_action()

    def _set_rating_action(self, rating: int) -> None:
        ids = self._selected_book_ids()
        if not ids:
            QMessageBox.information(self, "分级打星", "先在列表里选中一本或多本。")
            return
        done = self.ctx.library.set_rating(ids, rating)
        if not done:
            QMessageBox.information(self, "分级打星", "选中的书没有可改的记录。")
            return
        self.refresh(force=True)

    def _clean_sync_action(self) -> None:
        """多选逐本闭环：取回（缺则归档/云端）→ 清洗 → 重传 → 替换归档 → 删旧云端。"""
        ids = self._selected_book_ids()
        if not ids:
            QMessageBox.information(self, "自动清洗并同步", "先在列表里选中一本或多本。")
            return
        cleaned_n = 0
        model = self.table.selectionModel()
        if model is not None:
            for index in model.selectedRows():
                obj = self._model.row_object(index.row())
                if obj and obj.get("body_cleaned"):
                    cleaned_n += 1
        cleaned_n = min(cleaned_n, len(ids))
        cleaned_hint = (
            f"· 其中 {cleaned_n} 本已洗过（✓已洗），仍会重新清洗复核\n"
            if cleaned_n > 0 else ""
        )
        answer = QMessageBox.question(
            self, "自动清洗并同步",
            f"将对选中的 {len(ids)} 本逐本执行闭环：\n\n"
            f"{cleaned_hint}"
            "· 本地缺文件则从归档包取回（归档没有再从云端取回）\n"
            "· 清洗正文广告（写回前自动备份原件）\n"
            "· 重传覆盖云端旧本并回读校验\n"
            "· 替换归档包里的条目\n"
            "· 删除这本自己的旧云端路径\n\n"
            "未选中的其他书一律不动。继续？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
        )
        if answer != QMessageBox.Yes:
            return
        if getattr(self, "_clean_sync_worker", None) is not None \
                and self._clean_sync_worker.isRunning():
            return

        progress = QProgressDialog("正在自动清洗并同步…", "取消", 0, 100, self)
        progress.setWindowTitle("自动清洗并同步")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)

        def fn(emit):
            return self.ctx.body_clean.clean_and_sync_many(
                ids,
                progress=lambda p, t: emit(p, 0, t),
                status=lambda m: emit(0, 0, m),
            )

        worker = _BulkDeliveryWorker(fn, self)
        self._clean_sync_worker = worker

        def on_done(ok: bool, message: str, result: object) -> None:
            progress.close()
            if not ok:
                QMessageBox.warning(self, "自动清洗并同步失败", message)
                return
            self._render_clean_sync(dict(result or {}))
            self.refresh(force=True)

        worker.finished_with.connect(on_done)
        worker.start()

    def _render_clean_sync(self, r: dict) -> None:
        results = r.get("results") or [r]  # 兼容单本直接返回的结构
        cleaned = [x for x in results if x.get("ok") and x.get("cleaned")]
        skipped = [x for x in results if x.get("ok") and not x.get("cleaned")]
        failed = [x for x in results if not x.get("ok")]

        lines = [
            f"共处理 {len(results)} 本：清洗完成 {len(cleaned)}，"
            f"未改动 {len(skipped)}，失败 {len(failed)}",
        ]
        for x in cleaned:
            seg = (f"《{x.get('title', '')}》删行 {x.get('removed', 0)}，"
                   f"片段 {x.get('spans', 0)}")
            if x.get("restored_from"):
                seg += f"（取回：{x['restored_from']}）"
            seg += (f"；云端重传 {len(x.get('uploaded', []))}，"
                    f"归档替换：{'是' if x.get('archive_replaced') else '否'}")
            if x.get("cloud_deleted"):
                seg += f"，删旧云端 {len(x['cloud_deleted'])}"
            if x.get("archive_error"):
                seg += f"；归档未成功：{x['archive_error']}"
            lines.append(seg)
        for x in skipped:
            lines.append(f"· 《{x.get('title', '')}》未改动：{x.get('reason', '')}")
        for x in failed:
            lines.append(f"· 《{x.get('title', '')}》失败：{x.get('reason', '')}")

        if failed:
            QMessageBox.warning(self, "自动清洗并同步（有失败）", "\n".join(lines))
        else:
            QMessageBox.information(self, "处理完成", "\n".join(lines))

    # ---------- 正文清洗复核工作台 ----------
    def _body_review_action(self) -> None:
        """dry-run 出对照预览 → 逐本勾选采纳/保留 → 确认后再闭环写回。"""
        ids = self._selected_book_ids()
        if not ids:
            QMessageBox.information(self, "清洗复核", "先在列表里选中一本或多本。")
            return
        if getattr(self, "_body_review_worker", None) is not None \
                and self._body_review_worker.isRunning():
            return

        progress = QProgressDialog("正在生成清洗对照预览…", "取消", 0, 100, self)
        progress.setWindowTitle("清洗复核")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)

        def fn(emit):
            return self.ctx.body_clean.review_preview(book_ids=ids)

        worker = _BulkDeliveryWorker(fn, self)
        self._body_review_worker = worker

        def on_done(ok: bool, message: str, result: object) -> None:
            progress.close()
            if not ok:
                QMessageBox.warning(self, "预览失败", message)
                return
            samples = (result or {}).get("samples") or []
            if not samples:
                QMessageBox.information(self, "清洗复核", "没有可预览的本地实体。")
                return
            dlg = _BodyReviewDialog(self, samples)
            if not dlg.exec():
                return
            picked = dlg.selected_ids()
            if not picked:
                return
            self._body_review_apply(picked, dlg.review_decisions())

        worker.finished_with.connect(on_done)
        worker.start()

    def _body_review_apply(self, picked: list[str],
                           decisions_map: dict[str, dict] | None = None) -> None:
        answer = QMessageBox.question(
            self, "确认写回",
            f"将对勾选的 {len(picked)} 本执行闭环：清洗正文 → 按完结状态分盘重传（已完结→缤纷云，未完结/未知→小蓝）→ 替换归档条目。\n"
            "新正本在目标盘回读校验通过后，自动清理其他盘上的旧副本。继续？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
        )
        if answer != QMessageBox.Yes:
            return

        progress = QProgressDialog("正在按勾选清洗并同步…", "取消", 0, 100, self)
        progress.setWindowTitle("清洗复核 · 写回")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)

        def fn(emit):
            return self.ctx.body_clean.clean_and_sync_many(
                picked,
                progress=lambda p, t: emit(p, 0, t),
                status=lambda m: emit(0, 0, m),
                target_account_id=None,
                delete_old_cloud=True,
                decisions_map=decisions_map,
            )

        worker = _BulkDeliveryWorker(fn, self)
        self._body_review_worker = worker

        def on_done(ok: bool, message: str, result: object) -> None:
            progress.close()
            if not ok:
                QMessageBox.warning(self, "清洗写回失败", message)
                return
            self._render_body_review_result(dict(result or {}))
            self.refresh(force=True)

        worker.finished_with.connect(on_done)
        worker.start()

    def _render_body_review_result(self, r: dict) -> None:
        results = r.get("results") or []
        cleaned = [x for x in results if x.get("ok") and x.get("cleaned")]
        skipped = [x for x in results if x.get("ok") and not x.get("cleaned")]
        failed = [x for x in results if not x.get("ok")]

        pending: list[dict] = []
        for x in results:
            for p in x.get("pending_blue_delete") or []:
                pending.append({
                    "book_id": x.get("book_id", ""),
                    "title": x.get("title", ""),
                    "author": x.get("author", ""),
                    "new_path": "；".join(x.get("uploaded") or []),
                    "account_id": p.get("account_id"),
                    "old_path": p.get("path", ""),
                })
        list_path = self._export_pending_blue(pending) if pending else ""

        lines = [
            f"共处理 {len(results)} 本：清洗完成 {len(cleaned)}，"
            f"未改动 {len(skipped)}，失败 {len(failed)}",
        ]
        for x in cleaned:
            seg = (f"· 《{x.get('title', '')}》删行 {x.get('removed', 0)}，"
                   f"片段 {x.get('spans', 0)}，归档替换：{'是' if x.get('archive_replaced') else '否'}")
            if x.get("archive_error"):
                seg += f"；归档未成功：{x['archive_error']}"
            if x.get("cloud_deleted"):
                seg += f"；旧副本已清理 {len(x['cloud_deleted'])} 条"
            if x.get("cloud_delete_failed"):
                seg += f"；旧副本清理失败 {len(x['cloud_delete_failed'])} 条"
            lines.append(seg)
        for x in skipped:
            lines.append(f"· 《{x.get('title', '')}》未改动：{x.get('reason', '')}")
        for x in failed:
            lines.append(f"· 《{x.get('title', '')}》失败：{x.get('reason', '')}")
        if pending:
            lines.append(f"\n小蓝待删旧本 {len(pending)} 条，清单：{list_path}")

        if failed:
            QMessageBox.warning(self, "清洗复核（有失败）", "\n".join(lines))
        else:
            QMessageBox.information(self, "处理完成", "\n".join(lines))

    @staticmethod
    def _export_pending_blue(pending: list[dict]) -> str:
        import csv
        dev_dir = Path(r"F:\NCM\dev")
        dev_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = dev_dir / f"小蓝待删清单_{stamp}.csv"
        with path.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["book_id", "title", "author", "缤纷云新路径", "小蓝account_id", "小蓝旧路径"])
            for p in pending:
                w.writerow([p["book_id"], p["title"], p["author"], p["new_path"],
                            p["account_id"], p["old_path"]])
        return str(path)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        super().resizeEvent(event)
        bar = getattr(self, "action_bar", None)
        if bar is not None:
            bar.schedule_fit()

    # ---------- 回收站 ----------
    def _selected_book_ids(self) -> list[str]:
        if self._selected_ids:
            return list(self._selected_ids)
        # 选择信号偶发被双击的第二下打断时，_selected_ids 可能还没跟上视图；
        # 这里以视图里真正选中的行为准，避免按钮变灰、双击却提示“没选中”。
        model = self.table.selectionModel()
        if model is None:
            return []
        ids = []
        for index in model.selectedRows():
            obj = self._model.row_object(index.row())
            if obj:
                ids.append(obj["book_id"])
        return list(dict.fromkeys(ids))

    def _on_page_loaded(self, start: int, count: int) -> None:
        page = self._model._pages.get(start) or []
        for row in page:
            self._row_cache[row["book_id"]] = row
        if not self._selected_ids:
            return
        selection = self.table.selectionModel()
        if selection is None:
            return
        selection.blockSignals(True)
        try:
            for offset, row in enumerate(page):
                if row.get("book_id") in self._selected_ids:
                    selection.select(
                        self._model.index(start + offset, 0),
                        QItemSelectionModel.Select | QItemSelectionModel.Rows,
                    )
        finally:
            selection.blockSignals(False)

    def _on_selection_changed(self, *_args) -> None:
        """把视图选择同步成 book_id 集合；滚动到未加载页时不丢已选项。"""
        # 普通单击要丢掉跨页旧选择；Ctrl/Shift 才是在已有选择上增减。
        # 不能依赖 pressed 信号里的标记：Qt 先改选择再发 pressed，标记会晚一步。
        if not (QApplication.keyboardModifiers() & (Qt.ControlModifier | Qt.ShiftModifier)):
            self._selected_ids.clear()
        selected_rows = {index.row() for index in self.table.selectionModel().selectedRows()}
        for row in selected_rows:
            obj = self._model.row_object(row)
            if obj:
                self._selected_ids.add(obj["book_id"])
        current = self.table.currentIndex()
        if current.isValid():
            obj = self._model.row_object(current.row())
            if obj and obj["book_id"] not in {
                (self._model.row_object(row) or {}).get("book_id") for row in selected_rows
            }:
                # Ctrl 点一下取消选中：只移除当前这一本，别把其它页的选择一起清掉。
                self._selected_ids.discard(obj["book_id"])
        self._sync_edit_btn()

    def _apply_visible_selection(self) -> None:
        """把已按 book_id 记住的选择套到当前已加载的页，不触发递归信号。"""
        model = self.table.selectionModel()
        if model is None or not self._selected_ids:
            return
        model.blockSignals(True)
        try:
            self.table.clearSelection()
            for start, page in list(self._model._pages.items()):
                for offset, row in enumerate(page):
                    if row.get("book_id") in self._selected_ids:
                        model.select(
                            self._model.index(start + offset, 0),
                            QItemSelectionModel.Select | QItemSelectionModel.Rows,
                        )
        finally:
            model.blockSignals(False)
        self._sync_edit_btn()

    def _rows_for_ids(self, ids: list[str], limit: int | None = None) -> list[dict]:
        """按 book_id 取完整行；已在缓存里的直接用，未加载的按块查回来。"""
        wanted = list(dict.fromkeys(ids))
        found = [self._row_cache[book_id] for book_id in wanted if book_id in self._row_cache]
        missing = [book_id for book_id in wanted if book_id not in self._row_cache]
        if missing:
            try:
                rows = self.ctx.library.books_by_ids(
                    missing[:limit] if limit else missing, getattr(self, "_archived_ids", set())
                )
                for row in rows:
                    self._row_cache[row["book_id"]] = row
                by_id = {row["book_id"]: row for row in rows}
                found.extend(by_id[book_id] for book_id in missing if book_id in by_id)
            except Exception:  # noqa: BLE001
                pass
        if limit:
            return found[:limit]
        return found

    def _selected_page_ids(self) -> list[str]:
        page_count = min(VirtualBookModel.PAGE_SIZE, self._model.rowCount())
        ids: list[str] = []
        for i in range(page_count):
            obj = self._model.row_object(i)
            if obj:
                ids.append(obj["book_id"])
        return ids

    def _show_selection_note(self, count: int) -> None:
        base = getattr(self, "_count_base", "") or self.count_label.text()
        if base:
            self.count_label.setText(f"{base} · 已选 {count:,} 项")

    def _select_all_prompt(self) -> None:
        """仅用于「结果不超过一页」时直接全选当前页。"""
        ids = self._selected_page_ids()
        self._selected_ids = set(ids)
        self._apply_visible_selection()
        self._show_selection_note(len(ids))

    def _select_all_filtered(self) -> None:
        """Ctrl+A：全选当前筛选结果，不再弹确认框。

        只把 book_id 收进选中集合，表格仍只高亮当前页，所以 15,000 项也
        是毫秒级；真正的批量操作（改书名/归档/删除）执行前仍会二次确认。
        """
        total = self._model.rowCount()
        page_count = min(VirtualBookModel.PAGE_SIZE, total)
        if total <= page_count:
            self._select_all_prompt()
            return
        ids = self.ctx.library.list_book_ids(
            self.search.text().strip(), self._current_filters(),
            getattr(self, "_archived_ids", set()),
        )
        self._selected_ids = set(ids)
        self._apply_visible_selection()
        self._show_selection_note(len(ids))

    def _trash_selected(self) -> None:
        ids = self._selected_book_ids()
        if not ids:
            QMessageBox.information(self, "移入回收站", "请先在列表里选中书（Ctrl/Shift 可多选）。")
            return
        titles = [row["title"] for row in self._rows_for_ids(ids, limit=8)]
        if QMessageBox.question(
            self, "移入回收站",
            f"把 {len(ids)} 本移入回收站？\n" + "\n".join("· " + t for t in titles[:8])
            + ("\n…" if len(titles) > 8 else "")
            + "\n\n本地文件会挪进 Library\\_回收站\\，随时可以在「回收站」页恢复；"
            "云端副本会在后台一并收进网盘回收站（手机端看不到，恢复时挪回）。",
        ) != QMessageBox.Yes:
            return
        moved, failed = 0, []
        trashed_ids: list[str] = []
        progress = None
        cancelled = {"v": False}
        if len(ids) > 200:
            progress = QProgressDialog("正在移入最近删除…", "取消", 0, len(ids), self)
            progress.setWindowTitle("移入最近删除")
            progress.setWindowModality(Qt.WindowModal)
            progress.setMinimumDuration(0)
            progress.canceled.connect(lambda: cancelled.update(v=True))
        for index, book_id in enumerate(ids):
            if cancelled["v"]:
                break
            try:
                self.ctx.library.trash_book(book_id, self.ctx.safety, self.ctx.library_root)
                moved += 1
                trashed_ids.append(book_id)
            except Exception as exc:  # noqa: BLE001
                failed.append(str(exc))
            if progress is not None and index % 50 == 0:
                progress.setValue(index)
                QApplication.processEvents()
        if progress is not None:
            progress.close()
        _launch_trash_cloud_recycle(self, trashed_ids)
        text = f"已移入回收站 {moved} 本，去「回收站」页可以恢复或彻底删除。云端副本正在后台收进网盘回收站。"
        if progress is not None and cancelled["v"]:
            text += "\n已按取消停下，没处理的仍留在书库。"
        if failed:
            text += "\n失败：" + "；".join(failed[:4])
        QMessageBox.information(self, "移入回收站", text)
        self.refresh(force=True)

    def _archive_selected(self) -> None:
        """把选中书归档进 ZIP 字母包；书库记录和云端副本保留。"""
        ids = self._selected_book_ids()
        if not ids:
            QMessageBox.information(self, "本地 ZIP 归档", "请先在列表里选中要归档的书。")
            return
        ok, why = self.ctx.archive.available()
        if not ok:
            QMessageBox.warning(self, "归档不可用", why)
            return
        titles = [row["title"] for row in self._rows_for_ids(ids, limit=8)]
        if QMessageBox.question(
            self, "本地 ZIP 归档",
            f"把选中的 {len(ids)} 本压进 Archive 下的 ZIP 字母包？\n"
            + "\n".join("· " + t for t in titles[:8])
            + ("\n…" if len(titles) > 8 else "")
            + "\n\n按完结状态分成 已完结 / 未完结 / 完结未知，数字和符号归 #；"
            f"本地副本保留 {self.ctx.archive.retain_days()} 天后自动删，书库记录和云端副本保留。"
            "\n任何一步（复制旧包 / 追加 / 校验 / 原子替换）失败，源文件都原地保留。",
        ) != QMessageBox.Yes:
            return
        progress = QProgressDialog("准备归档…", "关闭", 0, 100, self)
        progress.setWindowTitle("本地 ZIP 归档")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setValue(0)

        def on_progress(value: int, text: str) -> None:
            progress.setValue(min(value, 100))
            progress.setLabelText(text)
            QApplication.processEvents()

        try:
            result = self.ctx.archive.archive_books(ids, on_progress)
        except Exception as exc:  # noqa: BLE001
            progress.close()
            QMessageBox.warning(self, "归档失败", f"归档没有开始或中途失败，源文件未删除：{exc}")
            return
        progress.close()
        skipped = list(result.get("skipped") or [])
        failed = list(result.get("failed") or [])
        packages = list(result["groups"])
        summary = (
            f"归档成功 {len(result['archived']):,} 本 · 跳过 {len(skipped):,} 本 · 失败 {len(failed):,} 本\n"
            f"写入 {len(packages)} 个包；本地副本保留 {self.ctx.archive.retain_days()} 天后自动删，"
            "书库记录和云端副本保留。"
        )
        sections = [
            ("包", packages),
            ("跳过（没有可用的本地源文件，没动）", skipped),
            ("失败（源文件已保留）", failed),
        ]
        prompts.report(self, "本地 ZIP 归档结果", summary, sections,
                       ctx=self.ctx, tag="archive")
        self.refresh(force=True)

    def _open_library_folder(self) -> None:
        open_folder(self.ctx.config.dir("library"))

    def _open_detail(self) -> None:
        book_id = self._current_book()
        if not book_id:
            return
        detail = self.ctx.library.book_detail(book_id)
        if detail:
            BookDetailDialog(detail, self).exec()

    # ---------- 单本编辑 ----------
    def _sync_edit_btn(self) -> None:
        ids = self._selected_book_ids()
        btn = getattr(self, "edit_btn", None)
        if btn is not None:
            btn.setEnabled(len(ids) == 1)
        clean_sync = getattr(self, "clean_sync_btn", None)
        if clean_sync is not None:
            clean_sync.setEnabled(bool(ids))

    def _edit_book_info(self, index=None) -> None:
        clicked = None
        if index is not None and index.isValid():
            clicked = self._model.row_object(index.row())
            selected_rows = self.table.selectionModel().selectedRows()
            if len(selected_rows) > 1:
                QMessageBox.information(
                    self, "编辑信息",
                    "一次只编辑一项：先在列表里选中一条（Ctrl 多选时这个按钮是灰的）。",
                )
                return
        if clicked:
            book_id = clicked["book_id"]
        else:
            ids = self._selected_book_ids()
            if len(ids) != 1:
                QMessageBox.information(self, "编辑信息", "一次只编辑一项：先在列表里选中一条（Ctrl 多选时这个按钮是灰的）。")
                return
            book_id = ids[0]
        info = self.ctx.library.book_edit_info(book_id)
        if not info:
            QMessageBox.warning(self, "编辑信息", "这一项已经不在资料里（可能被移入最近删除）。")
            return
        dialog = EditBookDialog(info, self, on_view=self._view_book_file)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()

        answer = None
        if not info["local_exists"] and info["has_cloud"]:
            answer = QMessageBox.question(
                self, "本地文件不在了",
                f"《{info['title']}》的本地文件已经不在，但云端有上传记录。\n\n"
                "· 是：从云端下载回本地 → 按新信息改名 → 重新上传 → "
                "自动删除旧云端文件，并替换本地 ZIP 归档旧条目（旧版本不再共存）\n"
                "· 否：只改数据库里的名称/来源/状态，不碰网盘和归档\n"
                "· 取消：什么都不改",
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
            )
            if answer == QMessageBox.Cancel:
                return
            if answer == QMessageBox.Yes and not self.ensure_vault_unlocked(
                "下载、重传和删除旧云端文件需要读取网盘凭据。"
            ):
                return

        auto_sync = bool(info["local_exists"] is False and info["has_cloud"]
                         and answer == QMessageBox.Yes)

        if auto_sync:
            progress = QProgressDialog("准备从云端取回…", "", 0, 0, self)
            progress.setWindowTitle("改信息并同步云端 / 归档")
            progress.setWindowModality(Qt.WindowModal)
            progress.setMinimumDuration(0)
            progress.setAutoClose(False)
            progress.setAutoReset(False)
            progress.setCancelButton(None)
            progress.show()

            def status(text: str) -> None:
                progress.setLabelText(text)
                QApplication.processEvents()

            try:
                result = self.ctx.upload.sync_edited_book(
                    book_id, values["title"], values["author"], values["completion"],
                    safety=self.ctx.safety, update_seq=values.get("update_seq"),
                    tags=values.get("tags"), summary=values.get("summary"),
                    status=status,
                )
            except Exception as exc:  # noqa: BLE001
                progress.close()
                QMessageBox.warning(
                    self, "同步失败",
                    f"{exc}\n\n书籍信息和本地文件可能已经按新书名改好；"
                    "旧云端文件没有被删除，确认原因后可再点一次编辑重试。",
                )
                self.refresh()
                return
            progress.close()
            self.refresh()

            text = (
                f"已保存并同步：{result['title']} · {result['author'] or '未知'} · "
                f"{self.COMPLETION_SHOW.get(result['completion'], result['completion'])}。"
            )
            if result["downloaded"]:
                text += f"\n从云端取回 {len(result['downloaded'])} 个文件。"
            if result["renamed"]:
                text += "\n本地改名：" + "；".join(result["renamed"][:4])
            if result["uploaded"]:
                text += "\n重新上传通过：" + "；".join(
                    u["remote_path"] for u in result["uploaded"][:3]
                )
            if result["archive_replaced"]:
                text += "\n本地 ZIP 归档条目已替换到新名字。"
            if result["cloud_deleted"]:
                text += f"\n旧云端文件已删除 {len(result['cloud_deleted'])} 个。"
            if result["cloud_skipped"]:
                text += ("\n以下旧云端路径仍被其他有效记录共用，已跳过：\n"
                         + "\n".join(result["cloud_skipped"][:4]))
            if result["cloud_delete_failed"]:
                text += ("\n\n旧云端删除失败，文件仍在网盘里：\n"
                         + "\n".join(result["cloud_delete_failed"][:4]))
            prompts.notify_skip(self, self.ctx, "编辑并同步完成", text, "edit_synced")
            return

        try:
            result = self.ctx.library.update_book_info(
                book_id, values["title"], values["author"], values["completion"],
                safety=self.ctx.safety, rename_local=bool(info["local_exists"]),
                update_seq=values.get("update_seq"),
                tags=values.get("tags"), summary=values.get("summary"),
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "保存失败", str(exc))
            return
        self.refresh()

        text = (
            f"已保存：{result['title']} · {result['author'] or '未知'} · "
            f"{self.COMPLETION_SHOW.get(result['completion'], result['completion'])}。"
        )
        if result["renamed"]:
            text += "\n本地文件改名：" + "；".join(result["renamed"][:4])
        want_cloud = bool(dialog.cloud_rename_enabled() and info.get("cloud"))
        if want_cloud and self.ensure_vault_unlocked("改云端文件名需要读取网盘凭据。"):
            try:
                cloud = self.ctx.upload.rename_cloud_book(
                    book_id, values["title"], values["author"], values["completion"],
                )
                if cloud["moved"]:
                    text += "\n云端改名（服务端 MOVE，0 流量）：" + "；".join(cloud["moved"][:4])
                if cloud["skipped"]:
                    text += "\n云端跳过：" + "；".join(cloud["skipped"][:2])
                if cloud["failed"]:
                    text += "\n云端改名失败：" + "；".join(cloud["failed"][:2])
            except Exception as exc:  # noqa: BLE001
                text += f"\n云端改名失败：{exc}"
        elif result["cloud_paths"]:
            text += (
                "\n\n注意：只改了数据库和本地文件，云端仍是旧文件名；"
                "需要同步时再编辑一次并勾选「同时改云端文件名」。旧名："
                + "、".join(Path(p).name for p in result["cloud_paths"][:3])
            )
        prompts.notify_skip(self, self.ctx, "编辑已保存", text, "edit_saved")

    def _view_book_file(self, book_id: str) -> None:
        """本地文件在就打开所在文件夹；只在 ZIP 里就临时解压后打开。"""
        info = self.ctx.library.book_edit_info(book_id)
        if not info:
            return
        local = next((item for item in info.get("local") or [] if item.get("exists")), None)
        if local:
            folder = Path(local["path"]).parent
            if folder.exists():
                os.startfile(str(folder))  # noqa: S606 - Windows 资源管理器
                return
        entry = self.ctx.archive.lookup_book(book_id)
        if not entry:
            QMessageBox.information(self, "查看文件", "这本书没有本地文件，也没有找到归档 ZIP。")
            return
        files = entry.get("files") or []
        inner = next((f.get("inner_name") for f in files if f.get("is_current")), "")
        inner = inner or (files[0].get("inner_name") if files else "")
        archive_path = self.ctx.archive.root() / str(entry.get("archive") or "")
        if not inner or not archive_path.exists():
            QMessageBox.warning(self, "查看文件", f"归档包不存在或包内索引缺文件名：\n{archive_path}")
            return
        target = self.ctx.config.data_root / "Temp" / "_查看" / book_id
        target.mkdir(parents=True, exist_ok=True)
        try:
            with zipfile.ZipFile(archive_path) as zf:
                zf.extract(inner, target)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "查看文件", f"从归档解压失败：{exc}")
            return
        os.startfile(str(target))  # noqa: S606

    def _regex_clean(self) -> None:
        """对选中书按自定义正则批量改书名/作者。"""
        ids = self._selected_book_ids()
        if not ids:
            QMessageBox.information(
                self, "正则清理",
                "先在列表里选中要处理的书。\n\n"
                "可以先用搜索框筛出目标（例如搜「推荐」），再按 Ctrl+A "
                "全选整个筛选结果，最后点这里。",
            )
            return
        selected = set(ids)
        rows = [
            {"book_id": row["book_id"], "title": row["title"], "author": row["author"]}
            for row in self._rows_for_ids(ids, limit=2000)
        ]
        dialog = RegexCleanDialog(rows, self, rules=self.ctx.rules)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        use_rules = bool(values.get("use_rules"))
        progress = QProgressDialog(
            "正在按总规则清理…" if use_rules else "正在批量正则清理…",
            "取消", 0, len(ids), self,
        )
        progress.setWindowTitle("总规则清理" if use_rules else "正则清理")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        cancelled = {"v": False}
        progress.canceled.connect(lambda: cancelled.update(v=True))

        def on_progress(done: int, total: int) -> None:
            if total:
                progress.setMaximum(total)
                progress.setValue(done)
                QApplication.processEvents()

        try:
            result = self.ctx.library.regex_edit_books(
                ids, values["pattern"], values["replacement"], values["target"],
                safety=self.ctx.safety, rename=values["rename"],
                progress=on_progress, should_stop=lambda: cancelled["v"],
                use_rules=use_rules,
            )
        except Exception as exc:  # noqa: BLE001
            progress.close()
            QMessageBox.warning(self, "总规则清理失败" if use_rules else "正则清理失败", str(exc))
            return
        progress.close()
        self.refresh(force=True)

        text = f"处理 {result['total']} 本，修改 {result['changed']} 本。"
        if result["renamed"]:
            text += f"\n本地文件重命名 {len(result['renamed'])} 个。"
        if result["skipped"]:
            text += "\n跳过：" + "；".join(result["skipped"][:5])
            if len(result["skipped"]) > 5:
                text += "…"
        if result["rename_failed"]:
            text += "\n重命名失败：" + "；".join(result["rename_failed"][:3])
        QMessageBox.information(self, "总规则清理完成" if use_rules else "正则清理完成", text)

    def _fetch_book_from_cloud(self, book_id: str) -> bool:
        """F4 分支 A：把这本书的当前文件从云端取回本地（失败就终止流程）。"""
        detail = self.ctx.library.book_detail(book_id) or {}
        file_ids = [
            item["file_id"]
            for content in (detail.get("contents") or [])
            for item in (content.get("files") or [])
            if item.get("is_current")
        ]
        if not file_ids:
            QMessageBox.warning(self, "下载", "找不到这本书的文件记录，无法从云端取回。")
            return False
        try:
            for file_id in file_ids:
                self.ctx.upload.fetch_from_cloud(file_id)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "下载失败", f"从云端取回文件失败，流程已终止：{exc}")
            return False
        return True

    def _export(self, fmt: str) -> None:
        default = Path.home() / f"小说书库清单.{fmt}"
        path, _ = QFileDialog.getSaveFileName(self, "导出清单", str(default), f"*.{fmt}")
        if not path:
            return
        ok, message = self.ctx.library.export_list(path, fmt)
        QMessageBox.information(self, "导出清单", message) if ok else QMessageBox.warning(self, "导出失败", message)

    # ---------- 上传 ----------
    def _upload_selected(self) -> None:
        if not self.ensure_vault_unlocked("上传到网盘需要读取加密保存的网盘密码。"):
            return
        ids = self._selected_book_ids()
        if not ids:
            QMessageBox.information(self, "上传", "先在列表里选中要上传的书（Ctrl/Shift 可多选）。")
            return
        try:
            picked = self._rows_for_ids(ids, limit=500)
            files: list[dict] = []
            skipped = 0
            for book_id in ids:
                got = self.ctx.upload.pending_files(book_id)
                if got:
                    files.extend(got)
                else:
                    skipped += 1
        except Exception as exc:  # noqa: BLE001
            logging.getLogger("novelcloud").exception("上传选中失败")
            QMessageBox.warning(self, "无法上传", f"{type(exc).__name__}: {exc}"[:300])
            return
        if not files:
            QMessageBox.information(
                self, "上传",
                f"选中的 {len(ids)} 本都已在云端校验通过，无需再上传。",
            )
            return
        if not self._confirm_big_files(files):
            return
        confirmed, overwrite = prompts.ask_upload_confirm(
            self, "上传选中书籍",
            f"把 {len(files)} 个文件上传到主网盘。",
            check_text="同时覆盖云端同名旧版本（不勾选则逐本确认）",
            informative="不勾选时，云端已有同名但大小不同的文件会停下等你确认；"
            "勾选后直接用本地当前版顶替云端旧版。",
        )
        if not confirmed:
            return
        try:
            tasks = self.ctx.upload.enqueue([f["file_id"] for f in files], overwrite=overwrite)
        except Exception as exc:  # noqa: BLE001
            logging.getLogger("novelcloud").exception("上传选中入队失败")
            QMessageBox.warning(self, "无法上传", f"{type(exc).__name__}: {exc}"[:300])
            return
        titles = "、".join(book["title"] for book in picked[:5]) + (" 等" if len(picked) > 5 else "")
        msg = f"已把 {len(tasks)} 个文件加入上传队列（{titles}），可在「任务中心」查看进度。"
        if skipped:
            msg += f"\n另有 {skipped} 本已在云端校验通过，已跳过。"
        prompts.notify_skip(self, self.ctx, "已加入上传队列", msg, "upload_queue_info")

    def _sync_device_share(self, include_all: bool = False) -> None:
        """同步设备共享 + 逐本归位，合并成一个入口。

        默认不显示已经确认「保留在设备共享」的旧文件；点提示框里的
        「全部重新归类」才把全部旧文件重新列出来。
        """
        if not self.ensure_vault_unlocked("同步设备共享需要读取网盘凭据。"):
            return
        try:
            info = self.ctx.device_sync.scan()
            all_existing = self.ctx.device_sync.existing_items(include_kept=True)
            existing = all_existing if include_all else self.ctx.device_sync.existing_items()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "同步 / 归位设备共享", f"读取失败：{exc}")
            return
        books = info["books"]
        base = str(info["device_dir"]).rstrip("/")
        existing_paths = {str(item.get("path") or "") for item in all_existing}
        new_books = [b for b in books if f"{base}/{b['name']}" not in existing_paths]
        kept_count = len(all_existing) - len(existing)
        if not new_books and not existing:
            if kept_count and not include_all:
                box = QMessageBox(self)
                box.setWindowTitle("同步 / 归位设备共享")
                box.setIcon(QMessageBox.Information)
                box.setText(
                    f"没有待同步的新文件；设备共享里还有 {kept_count} 本已归类/已确认保留的书，"
                    "默认不再显示。"
                )
                reclassify = box.addButton("全部重新归类", QMessageBox.ActionRole)
                box.addButton("关闭", QMessageBox.RejectRole)
                box.exec()
                if box.clickedButton() is reclassify:
                    self._sync_device_share(include_all=True)
                return
            QMessageBox.information(
                self, "同步 / 归位设备共享",
                f"网盘 {info['device_dir']} 里没有待同步的新文件，"
                "书库里也没有仍指向设备共享的旧文件。",
            )
            return
        from .dialogs import DeviceRelocateDialog

        dialog = DeviceRelocateDialog(
            existing, new_books, self,
            hidden_kept_count=0 if include_all else kept_count,
        )
        if dialog.exec() != QDialog.Accepted:
            return
        if dialog.show_all_requested():
            self._sync_device_share(include_all=True)
            return
        choices = dialog.choices()
        new_category = dialog.new_category_value()
        if not new_books and all(c["category"] == "设备共享" for c in choices):
            QMessageBox.information(self, "同步 / 归位设备共享", "全部选择保留在设备共享，没有需要处理的文件。")
            return
        # 所有旧文件（含本次没显示的已归类项）都要跳过，避免被当成新文件再同步一遍
        skip_paths = [item["path"] for item in all_existing]
        try:
            self.ctx.device_sync.sync_and_relocate(new_category, choices, skip_paths)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "同步 / 归位设备共享", f"无法开始任务：{exc}")
            return
        QMessageBox.information(
            self, "已加入任务队列",
            f"已提交：新文件 {len(new_books)} 个、已入库文件 {len(existing)} 个。进度在「任务中心」里看。",
        )
        self.refresh(force=True)

    def _clear_device_quarantine(self) -> None:
        """查看并清空「设备共享/_已判重」里留档的重复文件。"""
        if not self.ensure_vault_unlocked("查看已判重区需要读取网盘凭据。"):
            return
        try:
            items = self.ctx.device_sync.quarantine_items()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "已判重区", f"读取失败：{exc}")
            return
        if not items:
            QMessageBox.information(
                self, "已判重区",
                "「设备共享/_已判重」现在是空的。\n\n同步时判定为同一版的书会先挪到这里留档，不会直接删除。",
            )
            return
        total_mb = sum(item["size"] for item in items) / 1048576
        preview = "\n".join(f"· {item['name']}" for item in items[:8])
        more = f"\n…等共 {len(items)} 个" if len(items) > 8 else ""
        box = QMessageBox(self)
        box.setWindowTitle("已判重区")
        box.setIcon(QMessageBox.Warning)
        box.setText(
            f"「设备共享/_已判重」里有 {len(items)} 个留档文件，共 {total_mb:.1f} MB：\n\n"
            f"{preview}{more}"
        )
        box.setInformativeText(
            "这些是同步时判定为「库里已有完全相同一份」而挪过来的冗余文件，"
            "云端别处各有一份正本。\n删除不可恢复；仍被书库引用的会自动跳过。"
        )
        confirm = box.addButton("全部删除", QMessageBox.DestructiveRole)
        box.addButton("取消", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is not confirm:
            return
        try:
            result = self.ctx.device_sync.clear_quarantine()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "已判重区", f"清理失败：{exc}")
            return
        lines = [f"已删除 {result['deleted']} 个文件，释放 {result['freed'] / 1048576:.1f} MB。"]
        if result["skipped"]:
            lines.append(
                f"跳过 {len(result['skipped'])} 个（书库里还挂着记录，没敢删）："
                + "、".join(result["skipped"][:5])
            )
        if result["failed"]:
            lines.append(f"失败 {len(result['failed'])} 个：" + "；".join(result["failed"][:3]))
        QMessageBox.information(self, "已判重区", "\n".join(lines))

    def _clear_stale_cloud_copies(self) -> None:
        """处理云端「旧名副本」：能挪的挪进 _旧版 留档，重复记账的只清记录。"""
        if not self.ensure_vault_unlocked("处理旧名副本需要读取网盘凭据。"):
            return
        try:
            plan = self.ctx.upload.stale_cloud_plan()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "旧名副本", f"盘点失败：{exc}")
            return
        total = len(plan["move"]) + len(plan["record_only"])
        if not total:
            QMessageBox.information(
                self, "旧名副本",
                "现在没有需要处理的旧名副本。\n\n"
                "只有同一本书在云端留着旧名字的文件时才会出现；"
                "处理方式是挪进「_旧版/<书名>/」留档，不删文件。",
            )
            return
        preview = "\n".join(
            "· " + Path(i["path"]).name for i in (plan["move"] + plan["record_only"])[:8]
        )
        more = f"\n…等共 {total} 条" if total > 8 else ""
        skip = len(plan["skip_shared"]) + len(plan["skip_no_primary"]) + len(plan["unreachable"])
        box = QMessageBox(self)
        box.setWindowTitle("旧名副本")
        box.setIcon(QMessageBox.Question)
        box.setText(f"找到 {total} 条旧名副本：\n\n{preview}{more}")
        box.setInformativeText(
            f"· 挪进「_旧版」留档，不删文件：{len(plan['move'])} 个\n"
            f"· 只清重复记账：{len(plan['record_only'])} 条\n"
            f"· 需要人工看一眼、这次不动：{skip} 条\n\n"
            "挪动走云端服务端改名，不重新上传；清单另存一份到 Backup 目录。"
        )
        confirm = box.addButton("开始处理", QMessageBox.AcceptRole)
        box.addButton("取消", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is not confirm:
            return
        try:
            result = self.ctx.upload.clear_stale_cloud(plan)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "旧名副本", f"处理失败：{exc}")
            return
        lines = [
            f"已挪进 _旧版 {len(result['moved'])} 个，"
            f"清掉重复记录 {len(result['dropped'])} 条。"
        ]
        if result["skipped"]:
            lines.append(f"跳过 {result['skipped']} 条（别的书在用 / 唯一副本 / 网盘问不到）。")
        if result["failed"]:
            lines.append("没成：" + "；".join(result["failed"][:4]))
        if result["manifest"]:
            lines.append(f"清单：{result['manifest']}")
        QMessageBox.information(self, "旧名副本", "\n".join(lines))
        self.refresh()

    def _export_mobile_script(self) -> None:
        """按当前规则重新生成手机端脚本（本地 + 网盘各一份）。"""
        try:
            info = self.ctx.mobile_script.export()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "导出手机脚本", f"生成失败：{exc}")
            return
        text = (
            f"手机端脚本已重新生成。\n\n主脚本：{info['local']}\n"
            f"更新器：{info['updater_local']}\n"
            f"网盘：{info['remote'] or '（未上传）'}\n"
            f"更新器网盘：{info['updater_remote'] or '（未上传）'}\n"
            f"规则指纹：{info['stamp']}\n\n"
            "用法：把这两份 js 存到手机「文件」App，用 Scriptable 各打开一次完成导入，"
            "账号密码已经写进去了，不用手填。\n"
            "以后更新：手机上跑一次「NCM更新」，它会从云端拉最新主脚本覆盖，不用开电脑。\n"
            "首次运行主脚本会让你建一个 File Bookmark（名字 ncm_device_share），"
            "选「我的 iPhone」里的 小说书库/设备共享 文件夹即可。"
        )
        QMessageBox.information(self, "手机脚本已导出", text)

    def _update_opds(self) -> None:
        """生成静态 OPDS 并串行上传；生成和上传都在后台线程。"""
        worker = getattr(self, "_opds_worker", None)
        if worker is not None and worker.isRunning():
            QMessageBox.information(self, "生成 OPDS", "上一次 OPDS 生成/上传还在跑，等它结束再点。")
            return
        progress = QProgressDialog(
            "正在读取书库索引并生成 OPDS…\n"
            "生成后会按「书目页 → 索引 → manifest → root」串行上传；"
            "全部成功才覆盖 root，失败时旧目录保持可用。",
            "取消", 0, 1, self,
        )
        progress.setWindowTitle("生成 OPDS 目录")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.show()
        self._opds_progress = progress

        worker = _OPDSWorker(self.ctx.opds, self)
        self._opds_worker = worker
        progress.canceled.connect(worker.cancel)
        worker.progress.connect(self._on_opds_progress)
        worker.finished_with.connect(
            lambda ok, msg, info: self.opds_sync_done.emit(ok, msg, info)
        )
        worker.start()

    def _on_opds_progress(self, done: int, total: int, text: str) -> None:
        progress = getattr(self, "_opds_progress", None)
        if progress is None:
            return
        progress.setMaximum(max(1, total))
        progress.setValue(min(done, total))
        progress.setLabelText(text)

    def _on_opds_sync_done(self, ok: bool, message: str, info: dict) -> None:
        progress = getattr(self, "_opds_progress", None)
        if progress is not None:
            progress.close()
            progress.deleteLater()
            self._opds_progress = None
        self._opds_worker = None

        if not ok:
            box = QMessageBox(self)
            box.setWindowTitle("OPDS 未完成")
            box.setIcon(QMessageBox.Warning)
            box.setText(message)
            failures = (info or {}).get("failures") or (info or {}).get("orphan_errors") or []
            if failures:
                box.setDetailedText("\n".join(
                    f"{item.get('name')}：{item.get('error')}" for item in failures[:20]
                ))
            box.exec()
            return

        box = QMessageBox(self)
        box.setWindowTitle("OPDS 目录已生成")
        box.setIcon(QMessageBox.Information)
        box.setText(message)
        box.setInformativeText(
            "iPhone 的 閱讀 / Yuedu-reader 添加这个地址：\n"
            f"{info.get('feed_base') or ''}/root.txt\n\n"
            "账号密码填小蓝云盘的 Cloudreve 邮箱密码；旧 index.txt 保留不动。"
        )
        open_btn = box.addButton("打开本地 OPDS 目录", QMessageBox.ActionRole)
        box.addButton("知道了", QMessageBox.AcceptRole)
        box.exec()
        if box.clickedButton() == open_btn and info.get("local_dir"):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(info["local_dir"])))

    def _publish_catalogs(self) -> None:
        """一键发布：手机索引 + HTML 索引，两份一起生成并上传网盘。"""
        worker = getattr(self, "_publish_worker", None)
        if worker is not None and worker.isRunning():
            QMessageBox.information(self, "发布目录", "上一次发布还在跑，等它结束再点。")
            return
        progress = QProgressDialog(
            "①/② 生成并上传手机索引…\n"
            "两份目录依次上传：手机索引 → HTML 索引。\n"
            "某一份失败不影响另一份，结束时统一报告；第一次跑要几分钟，"
            "之后内容没变只传变化的部分。",
            "取消", 0, 100, self,
        )
        progress.setWindowTitle("发布目录到网盘")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.show()
        self._publish_progress = progress

        worker = _PublishWorker(self.ctx.publish, self)
        self._publish_worker = worker
        progress.canceled.connect(worker.cancel)
        worker.progress.connect(self._on_publish_progress)
        worker.finished_with.connect(self._on_publish_done)
        worker.start()

    def _on_publish_progress(self, done: int, total: int, text: str) -> None:
        progress = getattr(self, "_publish_progress", None)
        if progress is None:
            return
        progress.setMaximum(max(1, total))
        progress.setValue(min(done, total))
        progress.setLabelText(text)

    def _on_publish_done(self, ok: bool, message: str, info: dict) -> None:
        progress = getattr(self, "_publish_progress", None)
        if progress is not None:
            progress.close()
            progress.deleteLater()
            self._publish_progress = None
        self._publish_worker = None

        box = QMessageBox(self)
        box.setWindowTitle("目录已发布" if ok else "目录发布未全部成功")
        box.setIcon(QMessageBox.Information if ok else QMessageBox.Warning)
        box.setText(message.splitlines()[0] if message else "")
        box.setInformativeText("\n".join(message.splitlines()[1:]))
        if ok:
            feed = ((info or {}).get("steps", {}).get("opds", {}).get("info") or {}).get("feed_base")
            if feed:
                box.setDetailedText(
                    "iPhone 的 閱讀 / Yuedu-reader 地址：\n"
                    f"{feed}/root.txt\n\n"
                    "手机端云库索引：小说书库/书库索引.jsonl.gz\n"
                    "浏览器索引：小说书库/书库索引.html"
                )
        open_btn = box.addButton("打开本地目录", QMessageBox.ActionRole)
        box.addButton("知道了", QMessageBox.AcceptRole)
        box.exec()
        if box.clickedButton() is open_btn:
            local = ((info or {}).get("steps", {}).get("opds", {}).get("info") or {}).get("local_dir")
            if local:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(local)))

    def _update_library_html(self) -> None:
        """生成书库索引 HTML 并同步到网盘；生成/上传都在后台线程。"""
        progress = getattr(self, "_html_progress", None)
        if progress is not None and progress.isVisible():
            return
        progress = QProgressDialog(
            "正在生成书库索引 HTML，并上传到网盘…\n"
            "热点/弱网下会自动重试；连试两次仍失败时会压成 1.6 MB 轻量版再传，可能要多等一两分钟。",
            "", 0, 0, self,
        )
        progress.setWindowTitle("更新 HTML 索引")
        progress.setWindowModality(Qt.WindowModal)
        progress.setCancelButton(None)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.show()
        self._html_progress = progress
        self.ctx.library_index.export_async(
            callback=lambda ok, msg, _info: self.html_sync_done.emit(ok, msg)
        )

    def _on_html_sync_done(self, ok: bool, message: str) -> None:
        progress = getattr(self, "_html_progress", None)
        if progress is not None:
            progress.close()
            progress.deleteLater()
            self._html_progress = None
        if not ok:
            QMessageBox.warning(self, "更新 HTML 索引失败", message)
            return
        box = QMessageBox(self)
        box.setWindowTitle("HTML 索引已更新")
        box.setIcon(QMessageBox.Information)
        box.setText(message)
        box.setInformativeText(
            "网盘上的索引已经刷新；下次在浏览器打开可能还是缓存，"
            "按 Ctrl+F5 或下拉刷新即可看到新数据。"
        )
        open_btn = box.addButton("打开本地索引", QMessageBox.ActionRole)
        box.addButton("知道了", QMessageBox.AcceptRole)
        box.exec()
        if box.clickedButton() == open_btn:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.ctx.library_index.local_path)))

    def _confirm_big_files(self, files: list[dict]) -> bool:
        return confirm_oversize(self, self.ctx, files)

    def _speed_kbps(self) -> float | None:
        return primary_speed_kbps(self.ctx)

    def _upload_pending(self) -> None:
        try:
            files = self.ctx.upload.pending_files()
            if not files:
                QMessageBox.information(self, "上传", "没有待上传的当前版本文件。")
                return
            confirmed, overwrite = prompts.ask_upload_confirm(
                self, "上传全部待上传",
                f"将把 {len(files)} 个文件依次上传到主网盘。",
                check_text="同时覆盖云端同名旧版本（不勾选则逐本确认）",
                informative="不勾选时，云端已有同名但大小不同的文件会停下等你确认；"
                "勾选后直接用本地当前版顶替云端旧版。",
            )
            if not confirmed:
                return
            tasks = self.ctx.upload.enqueue([f["file_id"] for f in files], overwrite=overwrite)
        except Exception as exc:  # noqa: BLE001
            logging.getLogger("novelcloud").exception("上传全部待上传失败")
            QMessageBox.warning(
                self, "无法上传", f"{type(exc).__name__}: {exc}"[:300]
            )
            return
        prompts.notify_skip(self, self.ctx, "已加入上传队列",
                            f"共 {len(tasks)} 个文件进入任务队列。", "upload_queue_info")


# ================= 导入 =================
class BaiduAccountDialog(QDialog):
    """粘贴百度网盘 Cookie（BDUSS/STOKEN），加密保存在本机。"""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("百度网盘账号")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        tip = QLabel(
            "百度分享没有官方开放下载接口，这里用你浏览器里的登录 Cookie。\n"
            "获取方法：浏览器登录 pan.baidu.com → F12 → Application → Cookies → "
            "把 BDUSS 和 STOKEN 两项复制成一行，例如：BDUSS=...; STOKEN=...\n"
            "Cookie 等同账号凭据，只会加密保存在本机数据库，不写日志、不上传。"
        )
        tip.setObjectName("hint")
        tip.setWordWrap(True)
        layout.addWidget(tip)

        form = QFormLayout()
        self.name = QLineEdit("百度网盘")
        form.addRow("备注名", self.name)
        self.cookie = QPlainTextEdit()
        self.cookie.setPlaceholderText("BDUSS=...; STOKEN=...")
        self.cookie.setMaximumHeight(100)
        form.addRow("Cookie", self.cookie)
        layout.addLayout(form)

        existing = ctx.baidu_auth.get()
        if existing:
            status = QLabel("已保存一份百度 Cookie；重新粘贴并确定会覆盖旧的。")
            status.setObjectName("hint")
            status.setWordWrap(True)
            layout.addWidget(status)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _accept(self) -> None:
        from ..modules.baidu_pan import parse_cookie_text

        try:
            cookies = parse_cookie_text(self.cookie.toPlainText())
        except ValueError as exc:
            QMessageBox.warning(self, "Cookie 不完整", str(exc))
            return
        missing = [key for key in ("BDUSS", "STOKEN") if not cookies.get(key)]
        if missing:
            QMessageBox.warning(
                self, "Cookie 不完整",
                "缺少 " + "、".join(missing) + "。分享转存两项都必须有；"
                "只复制一部分会导致后面转存失败。",
            )
            return
        self._cookies = cookies
        self.accept()

    def values(self) -> dict:
        return {"name": self.name.text().strip() or "百度网盘", "cookies": self._cookies}


class BaiduShareDialog(QDialog):
    """输入分享链接和提取码；真正的读取/下载放到任务中心，避免界面卡住。"""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("百度分享导入")
        self.setMinimumWidth(620)
        layout = QVBoxLayout(self)
        account = ctx.baidu_auth.get()
        account_text = f"已设置：{account['name']}" if account else "未设置百度账号（请先点「百度账号」）"
        label = QLabel(account_text)
        label.setObjectName("hint")
        layout.addWidget(label)

        form = QFormLayout()
        self.link = QLineEdit()
        self.link.setPlaceholderText(
            "直接粘整段分享文案也行（链接 + 提取码会自动拆开）"
        )
        form.addRow("分享链接", self.link)
        self.password = QLineEdit()
        self.password.setPlaceholderText("提取码；没有就留空")
        self.password.setMaxLength(8)
        form.addRow("提取码", self.password)
        layout.addLayout(form)

        self.status = QLabel()
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        hint = QLabel(
            "流程：读取分享目录 → 转存到你自己的百度网盘临时目录 → 下载到 Inbox → "
            "交给现有导入流水线解压/识别/入库。下载完成后会删掉网盘临时目录。\n"
            "如果这个分享就是你自己网盘里的内容，会跳过转存，直接在网盘里定位原文件下载。\n"
            "百度非会员下载通常限速；大文件需要等，任务中心能看到进度和失败原因。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("下载并导入")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.link.textChanged.connect(self._on_link_changed)

    def _on_link_changed(self, text: str) -> None:
        """粘整段分享文案时自动拆出链接和提取码。"""
        from ..modules.baidu_pan import SHARE_URL_RE, parse_share_url

        text = text or ""
        match = SHARE_URL_RE.search(text)
        if not match:
            return
        extra = (text[: match.start()] + text[match.end():]).strip()
        if not extra:
            return
        clean = match.group(0)
        if not clean.lower().startswith("http"):
            clean = "https://" + clean
        self.link.blockSignals(True)
        self.link.setText(clean)
        self.link.blockSignals(False)
        pwd = ""
        try:
            pwd = parse_share_url(text).password
        except ValueError:
            pwd = ""
        if pwd and not self.password.text().strip():
            self.password.setText(pwd)
        if pwd:
            self.status.setText(f"已识别：链接 + 提取码 {pwd}")
        else:
            self.status.setText("已识别：分享链接")

    def _accept(self) -> None:
        from ..modules.baidu_pan import parse_share_url

        try:
            ref = parse_share_url(self.link.text(), self.password.text())
        except ValueError as exc:
            QMessageBox.warning(self, "分享链接不对", str(exc))
            return
        if not self.ctx.baidu_auth.get():
            QMessageBox.warning(self, "还没有百度账号", "请先点「百度账号」设置 BDUSS / STOKEN。")
            return
        self._ref = ref
        self.accept()

    def values(self) -> dict:
        ref = self._ref
        return {"share_url": ref.url, "pwd": ref.password}


class ImportPage(BasePage):
    def __init__(self, ctx):
        super().__init__(ctx)
        title = QLabel("导入中心")
        title.setObjectName("title")
        self.root.addWidget(title)

        actions = QHBoxLayout()
        btn_files = QPushButton("导入文件…")
        btn_files.clicked.connect(self._pick_files)
        actions.addWidget(btn_files)
        btn_folder = QPushButton("导入文件夹…")
        btn_folder.clicked.connect(self._pick_folder)
        actions.addWidget(btn_folder)
        btn_rule = QPushButton("按包正则导入…")
        btn_rule.setToolTip(
            "只给一个压缩包指定文件名正则：可以先用正则清洗，也可以用命名分组直接取书名/作者；"
            "规则只对这次导入生效，不写进全局规则库"
        )
        btn_rule.clicked.connect(self._pick_archive_with_rule)
        actions.addWidget(btn_rule)
        btn_baidu = QPushButton("百度分享导入…")
        btn_baidu.setToolTip(
            "读取百度网盘分享链接，转存到你的网盘临时目录后下载，再自动解压/识别/入库；"
            "需要先在「百度账号」里保存 BDUSS / STOKEN"
        )
        btn_baidu.clicked.connect(self._import_baidu_share)
        actions.addWidget(btn_baidu)
        btn_baidu_auth = QPushButton("百度账号…")
        btn_baidu_auth.clicked.connect(self._configure_baidu_account)
        actions.addWidget(btn_baidu_auth)
        btn_open = QPushButton("打开 Inbox")
        btn_open.clicked.connect(lambda: open_folder(self.ctx.config.dir("inbox")))
        actions.addWidget(btn_open)
        self.btn_last_result = QPushButton("看上一批结果")
        self.btn_last_result.setToolTip("弹窗关掉了也能回看：上一批导入了多少、哪些留着待确认、哪些没进来")
        self.btn_last_result.clicked.connect(self._show_last_import_result)
        actions.addWidget(self.btn_last_result)
        actions.addStretch(1)
        self.root.addLayout(actions)

        watch_box = QGroupBox("监控目录（文件大小稳定后自动导入）")
        watch_layout = QVBoxLayout(watch_box)
        self.watch_list = QListWidget()
        self.watch_list.setMaximumHeight(140)
        watch_layout.addWidget(self.watch_list)
        watch_buttons = QHBoxLayout()
        add_watch = QPushButton("添加监控目录…")
        add_watch.clicked.connect(self._add_watch)
        watch_buttons.addWidget(add_watch)
        remove_watch = QPushButton("移除选中")
        remove_watch.clicked.connect(self._remove_watch)
        watch_buttons.addWidget(remove_watch)
        scan_now = QPushButton("立即扫描")
        scan_now.clicked.connect(self._scan_now)
        watch_buttons.addWidget(scan_now)
        force_btn = QPushButton("强制重新导入")
        force_btn.setToolTip("监控目录里连之前处理过的文件也再走一遍（书已在库会走查重，不会重复建记录）")
        force_btn.clicked.connect(self._force_reimport)
        watch_buttons.addWidget(force_btn)
        self.watch_toggle = QCheckBox("启用监控")
        self.watch_toggle.setChecked(bool(ctx.config.get("watch_enabled", True)))
        self.watch_toggle.stateChanged.connect(self._toggle_watch)
        watch_buttons.addWidget(self.watch_toggle)
        watch_buttons.addStretch(1)
        watch_layout.addLayout(watch_buttons)
        self.root.addWidget(watch_box)

        recent_box = QGroupBox("最近导入任务")
        recent_layout = QVBoxLayout(recent_box)
        self.table = make_table(["时间", "状态", "说明", "进度"], [140, 90, 520, 70])
        recent_layout.addWidget(self.table)
        self.root.addWidget(recent_box, 1)

    def refresh(self) -> None:
        self.watch_list.clear()
        for item in self.ctx.config.get("watch_dirs") or []:
            self.watch_list.addItem(str(item))
        tasks = [
            t for t in self.ctx.task_center.list_tasks(limit=60)
            if t["type"] in ("import", "baidu_share")
        ]
        self.table.setRowCount(len(tasks))
        for index, task in enumerate(tasks):
            fill_row(self.table, index, [
                format_local_time(task["created_at"]),
                task["status_label"],
                task["message"] or task["payload"].get("source", ""),
                f"{task['progress']}%",
            ], payload=task["task_id"])

    # ---- 动作 ----
    def _show_last_import_result(self) -> None:
        """只读回看上一批导入的去处：弹窗被手滑关掉、或被别的窗口挡住时，从这里补看。"""
        try:
            tasks = self.ctx.task_center.list_tasks(
                types=["import", "baidu_share"], limit=1, with_payload=True)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "读不到导入记录", str(exc))
            return
        if not tasks:
            QMessageBox.information(self, "还没有导入记录", "先导入一批书，这里就能回看那一批的去处。")
            return
        task = tasks[0]
        payload = task.get("payload") or {}
        books = list(payload.get("review_books") or [])
        extras = {key: list(payload.get(key) or [])
                  for key in ("duplicates", "others", "failed")}
        source = str(payload.get("source") or "")
        name = source.replace("\\", "/").rstrip("/").split("/")[-1] if source else ""
        when = format_local_time(task.get("finished_at") or task.get("created_at") or "")
        note = f"来源：{name}" if name else ""
        if when:
            note = f"{note}｜完成于 {when}" if note else f"完成于 {when}"
        dialog = ImportConfirmDialog(books, note, self, extras=extras,
                                     heading="上一批导入结果（只读）", readonly=True)
        dialog.exec()

    def _pick_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择要导入的文件", str(self.ctx.config.dir("inbox")),
            "支持的文件 (*.zip *.rar *.7z *.iso *.tar *.txt *.epub *.mobi *.azw *.azw3 *.pdf);;所有文件 (*.*)",
        )
        if not paths:
            return
        ids = self.ctx.importer.enqueue_many([Path(p) for p in paths])
        skipped = list(getattr(self.ctx.importer, "last_skipped", []) or [])
        if not ids:
            lines = ["没有提交成功，一个任务都没建："]
            lines += [f"· {item['name']}：{item['reason']}" for item in skipped[:8]]
            QMessageBox.warning(self, "没有导入任何文件", "\n".join(lines))
            return
        text = f"提交 {len(ids)} 个导入任务。"
        if skipped:
            text += f"\n另外 {len(skipped)} 个没提交：" + "；".join(
                f"{item['name']}（{item['reason']}）" for item in skipped[:4])
        QMessageBox.information(self, "已加入队列", text)

    def _pick_archive_with_rule(self) -> None:
        """选一个压缩包，先给它配「本包专用文件名正则」，再入队。"""
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择要按本包正则解析的压缩包", str(self.ctx.config.dir("inbox")),
            "压缩包 (*.zip *.rar *.7z *.iso *.tar);;所有文件 (*.*)",
        )
        if not paths:
            return
        if len(paths) > 1:
            QMessageBox.information(
                self, "一次一个包",
                "本包正则是按单个压缩包生效的，一次只能选一个；先把这批包分开导入。",
            )
            return
        archive = Path(paths[0])
        samples = list_archive_names(
            archive,
            find_seven_zip(self.ctx.config.get("seven_zip_path", "")),
            limit=20,
        )
        dialog = NameRuleDialog(
            self.ctx, samples,
            heading=f"给「{archive.name}」指定本包文件名正则",
            scope_note=(
                "这条正则只用于这个包：包里的文件名先用它清洗（或直接取书名/作者），"
                "再走正常入库流程。规则不写进全局规则库，也不影响别的包。"
            ),
            accept_text="按这条规则导入",
            show_force=False,
        )
        if dialog.exec() != QDialog.Accepted:
            return
        task_id = self.ctx.importer.enqueue(
            archive,
            source_kind="manual-rule",
            name_rule=dialog.values(),
        )
        if not task_id:
            skipped = list(getattr(self.ctx.importer, "last_skipped", []) or [])
            reason = skipped[-1]["reason"] if skipped else "没有提交成功"
            QMessageBox.warning(
                self, "没有提交",
                f"{reason}\n\n如果这个包以前导入过，说明这批书已经在库里了："
                "请到「待确认中心」选中其中一本，点「本包正则」重识别，"
                "不要重复导入，免得同名书被建成两条记录。",
            )
            return
        QMessageBox.information(
            self, "已加入队列",
            f"已提交「{archive.name}」，按本包正则解析。\n去「任务中心」看进度；导入完成后会照常弹核对窗。",
        )

    def _configure_baidu_account(self) -> bool:
        if not self.ensure_vault_unlocked(
            "保存百度网盘 Cookie 需要用主密码加密。请输入主密码后继续。"
        ):
            return False
        dialog = BaiduAccountDialog(self.ctx, self)
        if dialog.exec() != QDialog.Accepted:
            return False
        values = dialog.values()
        try:
            self.ctx.baidu_auth.save(values["cookies"], values["name"])
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "保存失败", str(exc))
            return False
        QMessageBox.information(self, "已保存", "百度 Cookie 已加密保存；现在可以读分享链接了。")
        return True

    def _import_baidu_share(self) -> None:
        if not self.ensure_vault_unlocked(
            "百度分享下载需要读取加密保存的 Cookie。请输入主密码后继续。"
        ):
            return
        if not self.ctx.baidu_auth.get():
            if QMessageBox.question(
                self, "还没有百度账号",
                "百度分享导入需要你的 BDUSS / STOKEN。现在先设置吗？",
            ) != QMessageBox.Yes:
                return
            if not self._configure_baidu_account():
                return
        dialog = BaiduShareDialog(self.ctx, self)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        account = self.ctx.baidu_auth.get()
        if not account:
            QMessageBox.warning(self, "还没有百度账号", "请先设置百度 Cookie。")
            return
        task_id = self.ctx.task_center.submit(
            TaskType.BAIDU_SHARE,
            {
                "share_url": values["share_url"],
                "pwd": values["pwd"],
                "account_id": account["id"],
            },
            priority=80,
        )
        QMessageBox.information(
            self, "已加入队列",
            "已提交百度分享下载任务。\n"
            "去「任务中心」看下载进度；下载完成后会自动提交解压/识别/入库任务。\n"
            "如果百度要求图形验证码或 Cookie 失效，任务会带着具体原因失败。",
        )

    def _pick_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择要导入的文件夹", str(self.ctx.config.dir("inbox")))
        if not folder:
            return
        ids = self.ctx.importer.enqueue_folder(Path(folder))
        skipped = list(getattr(self.ctx.importer, "last_skipped", []) or [])
        text = f"扫描并提交 {len(ids)} 个导入任务。"
        if not ids:
            text = "这个文件夹里没有可以导入的文件。"
            if skipped:
                text += "\n" + "；".join(f"{item['name']}（{item['reason']}）" for item in skipped[:4])
        QMessageBox.information(self, "已加入队列", text)

    def _add_watch(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择监控目录", str(Path.home()))
        if not folder:
            return
        dirs = list(self.ctx.config.get("watch_dirs") or [])
        if folder not in dirs:
            dirs.append(folder)
            self.ctx.config.set("watch_dirs", dirs)
            self.ctx.config.save()
            self.ctx.importer.start_watching()
            self.refresh()

    def _remove_watch(self) -> None:
        item = self.watch_list.currentItem()
        if not item:
            return
        dirs = [d for d in (self.ctx.config.get("watch_dirs") or []) if d != item.text()]
        self.ctx.config.set("watch_dirs", dirs)
        self.ctx.config.save()
        self.refresh()

    def _scan_now(self) -> None:
        ids = self.ctx.importer.scan_once(force=True)
        QMessageBox.information(self, "扫描完成", self._scan_report(len(ids)))

    def _scan_report(self, added: int) -> str:
        skipped = list(getattr(self.ctx.importer, "last_skipped", []) or [])
        text = f"新增 {added} 个导入任务。"
        if not skipped:
            if added == 0:
                text += "\n监控目录里没有可导入的文件（或者目录已不存在）。"
            return text
        kinds: dict[str, int] = {}
        for item in skipped:
            kinds[item.get("kind", "")] = kinds.get(item.get("kind", ""), 0) + 1
        lines = [f"跳过 {len(skipped)} 个文件："]
        for item in skipped[:6]:
            lines.append(f"· {item['name']} — {item['reason']}")
        if len(skipped) > 6:
            lines.append(f"…另有 {len(skipped) - 6} 个")
        text += "\n\n" + "\n".join(lines)
        if kinds.get("already"):
            text += (
                "\n\n说明：「已导入过」是按 路径 + 大小 + 修改时间 认定的，"
                "同一个包放回原处不会被重复导入。真要再走一遍，点「强制重新导入」。"
            )
        if kinds.get("stabilizing"):
            text += "\n「大小还没稳定」是防止半截文件被误处理，等一会儿自动就会进来（也可用「强制重新导入」跳过等待）。"
        return text

    def _force_reimport(self) -> None:
        dirs = self.ctx.importer.watch_dirs
        if not dirs:
            QMessageBox.information(self, "强制重新导入", "还没有监控目录，先点「添加监控目录…」。")
            return
        if QMessageBox.question(
            self, "强制重新导入",
            f"把 {len(dirs)} 个监控目录里的文件全部再导入一遍（包括之前已经处理过的）？\n\n"
            "同一个包会重新解压、重新识别；书已经在库里的会走查重，不会重复建同名书，"
            "但会多花一些时间和临时磁盘空间。",
        ) != QMessageBox.Yes:
            return
        ids: list[str] = []
        for folder in dirs:
            ids.extend(self.ctx.importer.enqueue_folder(folder, source_kind="watch", force=True))
        QMessageBox.information(
            self, "强制重新导入",
            f"已提交 {len(ids)} 个导入任务，去「任务中心」看进度。" if ids else "没有可提交的文件。",
        )

    def _toggle_watch(self, state) -> None:
        enabled = bool(state)
        self.ctx.config.set("watch_enabled", enabled)
        self.ctx.config.save()
        if enabled:
            self.ctx.importer.start_watching()
        else:
            self.ctx.importer.stop_watching()


# ================= 任务 =================
class TasksPage(BasePage):
    goto_confirm = Signal()

    def __init__(self, ctx):
        super().__init__(ctx)
        header = QHBoxLayout()
        title = QLabel("任务中心")
        title.setObjectName("title")
        header.addWidget(title)
        header.addStretch(1)
        self.filter = QComboBox()
        self.filter.addItem("全部", None)
        for status, label in TaskStatus.LABELS.items():
            self.filter.addItem(label, status)
        self.filter.currentIndexChanged.connect(lambda _: self.refresh())
        header.addWidget(self.filter)
        self.root.addLayout(header)

        self.run_hint = QLabel("")
        self.run_hint.setObjectName("hint")
        self.root.addWidget(self.run_hint)

        self.table = make_table(
            ["创建时间", "类型", "状态", "进度", "书名/对象", "说明", "尝试"],
            [120, 75, 80, 60, 190, 360, 45],
        )
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)  # 支持 Ctrl/Shift 多选，批量取消
        self.table.doubleClicked.connect(self._act_on_selected)
        self.root.addWidget(self.table)

        buttons = QHBoxLayout()
        btn_cancel = QPushButton("取消任务")
        btn_cancel.clicked.connect(self._cancel)
        buttons.addWidget(btn_cancel)
        btn_retry = QPushButton("失败重试")
        btn_retry.clicked.connect(self._retry)
        buttons.addWidget(btn_retry)
        btn_fill = QPushButton("输入密码并继续")
        btn_fill.clicked.connect(self._supply_password)
        buttons.addWidget(btn_fill)
        btn_vault = QPushButton("用密码库全部试")
        btn_vault.setToolTip("不手输密码：拿「压缩包密码库」里所有启用的密码挨个试一遍（适合一次试多个候选）")
        btn_vault.clicked.connect(self._retry_with_vault)
        buttons.addWidget(btn_vault)
        btn_confirm = QPushButton("去待确认")
        btn_confirm.clicked.connect(lambda: self.goto_confirm.emit())
        buttons.addWidget(btn_confirm)
        btn_detail = QPushButton("查看详情")
        btn_detail.clicked.connect(self._show_detail)
        buttons.addWidget(btn_detail)
        btn_clean = QPushButton("清理已结束")
        btn_clean.setToolTip("把成功/失败/已取消的任务记录从列表里删掉，只留还在等你的（不碰书库和磁盘文件）")
        btn_clean.clicked.connect(self._clean_finished)
        buttons.addWidget(btn_clean)
        buttons.addStretch(1)
        self.root.addLayout(buttons)

        self._tasks: list[dict] = []

    def refresh(self) -> None:
        status = self.filter.currentData()
        # 表格只需要状态/进度/消息，payload（整批书清单）不解析，省下几十毫秒
        tasks = self.ctx.task_center.list_tasks(
            [status] if status else None, limit=200, with_payload=False,
            with_targets=True,
        )
        self._tasks = tasks
        try:
            counts = self.ctx.task_center.status_counts()
        except Exception:  # noqa: BLE001
            counts = {}
        running = counts.get(TaskStatus.RUNNING, 0)
        pending = counts.get(TaskStatus.PENDING, 0)
        waiting = (counts.get(TaskStatus.WAITING_PASSWORD, 0)
                   + counts.get(TaskStatus.WAITING_CONFIRM, 0))
        done = (counts.get(TaskStatus.SUCCESS, 0)
                + counts.get(TaskStatus.FAILED, 0)
                + counts.get(TaskStatus.CANCELLED, 0))
        self.run_hint.setText(
            f"运行中 {running}  ·  排队 {pending}  ·  等你操作 {waiting}  ·  已结束 {done}"
            + ("    （正在跑的任务固定排在列表最上面）" if running else "")
        )
        self.table.setRowCount(len(tasks))
        colors = palette()
        for index, task in enumerate(tasks):
            fill_row(self.table, index, [
                format_local_time(task["created_at"]),
                TYPE_LABELS.get(task["type"], task["type"]),
                task["status_label"],
                f"{task['progress']}%",
                task.get("target_title") or "—",
                task["message"],
                f"{task['attempts']}",
            ], payload=task["task_id"])
            row_tint = None
            if task["status"] == TaskStatus.FAILED:
                row_tint = (colors["failed_bg"], colors["failed_text"])
            elif task["status"] in (TaskStatus.WAITING_PASSWORD, TaskStatus.WAITING_CONFIRM):
                row_tint = (colors["warn_bg"], colors["warn_text"])
            if row_tint:
                for col in range(7):
                    item = self.table.item(index, col)
                    item.setBackground(QColor(row_tint[0]))
                    item.setForeground(QColor(row_tint[1]))

    def _selected(self) -> dict | None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._tasks):
            return None
        return self._tasks[row]

    def _selected_tasks(self) -> list[dict]:
        """取选中行；单点没形成 selection 时退回 currentRow。"""
        rows = sorted({index.row() for index in self.table.selectedIndexes()})
        if not rows and self.table.currentRow() >= 0:
            rows = [self.table.currentRow()]
        return [self._tasks[r] for r in rows if 0 <= r < len(self._tasks)]

    def _cancel(self) -> None:
        tasks = self._selected_tasks()
        if not tasks:
            QMessageBox.information(
                self, "还没选任务",
                "先在列表里点一行（按住 Ctrl 或 Shift 可以多选），再点「取消任务」。",
            )
            return
        if len(tasks) > 1 and QMessageBox.question(
            self, "取消任务", f"取消选中的 {len(tasks)} 个任务？\n\n"
            "· 排队中、等密码、等确认的：立刻变「已取消」\n"
            "· 正在跑的：只发取消请求，它会在下一个检查点停下\n"
            "· 已经成功的：不受影响",
        ) != QMessageBox.Yes:
            return
        # 有导入任务在跑时写库可能压着几秒，先换成沙漏光标，让点击有即时反馈
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            counts = {"cancelled": 0, "stopping": 0, "finished": 0, "failed": 0, "notfound": 0}
            for task in tasks:
                outcome = self.ctx.task_center.cancel(task["task_id"])
                counts[outcome] = counts.get(outcome, 0) + 1
                if outcome == "finished" and task["status"] == TaskStatus.FAILED:
                    counts["failed"] += 1
            self.refresh()
        finally:
            QApplication.restoreOverrideCursor()
        lines: list[str] = []
        if counts["cancelled"]:
            lines.append(f"· {counts['cancelled']} 个已取消")
        if counts["stopping"]:
            lines.append(f"· {counts['stopping']} 个正在跑的已发出取消请求，等当前步骤收尾后变「已取消」")
        done_failed = counts["failed"]
        done_other = counts["finished"] - done_failed
        if done_failed:
            lines.append(f"· {done_failed} 个已经是「失败」状态，取消对它们无效；要重来请点「失败重试」，要清掉记录请用「清理已结束」")
        if done_other:
            lines.append(f"· {done_other} 个已经结束了（成功/已取消），没有可取消的东西")
        QMessageBox.information(self, "取消任务", "\n".join(lines) if lines else "没有可取消的任务。")

    def _clean_finished(self) -> None:
        """把已经结束（成功 / 失败 / 已取消）的任务记录全部清掉，只留未完成的。

        不再只清当前列表的 200 条：按状态直接扫库，几千条一次删完。
        """
        try:
            counts = self.ctx.task_center.status_counts()
        except Exception:  # noqa: BLE001
            counts = {}
        finished_total = sum(
            counts.get(state, 0)
            for state in (TaskStatus.SUCCESS, TaskStatus.FAILED, TaskStatus.CANCELLED)
        )
        if not finished_total:
            QMessageBox.information(self, "清理已结束", "当前没有已结束的任务。")
            return
        if QMessageBox.question(
            self, "清理已结束",
            f"清理全部 {finished_total} 条已结束的记录（成功/失败/已取消）？\n\n"
            "不是只清列表里显示的 200 条，是整个任务表一次清完。"
            "只删任务记录，不碰书库、不碰磁盘上的文件。失败的那种「加密包没密码」的包，"
            "删记录不影响以后重新导入。",
        ) != QMessageBox.Yes:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            removed, kept = self.ctx.task_center.purge_all_finished()
        finally:
            QApplication.restoreOverrideCursor()
        self.refresh()
        text = f"已清掉 {removed} 条已结束的任务记录。"
        if kept:
            text += f"\n\n{kept} 条导入记录没删：它们的「导入完成」结果还没弹窗告诉过你，删了那批书的去处就查不到了。"
        QMessageBox.information(self, "清理已结束", text)

    def _retry(self) -> None:
        tasks = self._selected_tasks()
        if not tasks:
            return
        blocked = [t for t in tasks
                   if "密码库未解锁" in f"{t.get('error') or ''} {t.get('message') or ''}"]
        if blocked and not self.ensure_vault_unlocked(
                f"有 {len(blocked)} 个任务是因为密码库锁定失败的。请输入主密码，解锁后再重试。"):
            return
        version_tasks = [t for t in tasks if t["type"] == TaskType.VERSION_UPDATE]
        if len(tasks) > 1 and version_tasks:
            extra = (f"其中 {len(version_tasks)} 个版本更新会合并成一个批量任务跑，"
                     "同一个归档包只重写一次。" if len(version_tasks) > 1 else "")
            if QMessageBox.question(
                self, "批量重试",
                f"重试选中的 {len(tasks)} 个任务？\n\n{extra}"
                "\n· 失败的会重新排队\n· 不是失败/已取消的会跳过"
            ) != QMessageBox.Yes:
                return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            report = self.ctx.task_center.retry_many([t["task_id"] for t in tasks])
            self.refresh()
        finally:
            QApplication.restoreOverrideCursor()
        bits = []
        if report.get("retried"):
            bits.append(f"{report['retried']} 个任务已重新排队")
        if report.get("merged_books"):
            bits.append(f"{report['merged_tasks']} 个版本更新任务合并成 1 个批量任务"
                        f"（{report['merged_books']} 本，归档按包只重写一次）")
        if report.get("skipped"):
            bits.append(f"{report['skipped']} 个跳过（不是失败/已取消）")
        if not bits:
            QMessageBox.information(self, "无法重试", "只有失败或已取消的任务可以重试。")
            return
        QMessageBox.information(self, "已重试", "\n".join(f"· {b}" for b in bits))

    def _supply_password(self) -> None:
        task = self._selected() or next(
            (t for t in self._tasks if t["status"] == TaskStatus.WAITING_PASSWORD), None
        )
        if not task or task["status"] != TaskStatus.WAITING_PASSWORD:
            prompts.notify_skip(self, self.ctx, "无需密码", "当前没有等待密码的任务。",
                                "no_waiting_password")
            return
        dialog = ArchivePasswordDialog(task["message"], self)
        if dialog.exec() != QDialog.Accepted:
            return
        password = dialog.password.text()
        if not password:
            return
        self.ctx.task_center.resume(task["task_id"], {"temp_passwords": [password]})
        if dialog.save.isChecked():
            try:
                src = str((task.get("payload") or {}).get("source") or "")
                source = Path(src).name if src else (task.get("message") or "")[:120]
                self.ctx.passwords.add(password, note="等待密码时输入", source=source)
            except Exception:  # noqa: BLE001
                pass
        self.refresh()

    def _retry_with_vault(self) -> None:
        """不手输密码，直接把密码库里所有候选挨个试一遍。

        没选中的话，把所有「等待密码」的任务一起试（一次点，4 个包一起跑）。
        """
        selected = self._selected()
        if selected and selected["status"] == TaskStatus.WAITING_PASSWORD:
            targets = [selected]
        else:
            targets = [t for t in self._tasks if t["status"] == TaskStatus.WAITING_PASSWORD]
        if not targets:
            prompts.notify_skip(self, self.ctx, "无需密码", "当前没有等待密码的任务。",
                                "no_waiting_password")
            return
        if not self.ensure_vault_unlocked(
            "用密码库全部试需要先解锁密码库，读取里面的候选密码。"
        ):
            return
        try:
            candidates = self.ctx.passwords.candidates()
        except Exception:  # noqa: BLE001
            candidates = []
        if not candidates:
            prompts.notify_skip(
                self, self.ctx, "密码库是空的",
                "先去「压缩包密码库」页点「批量粘贴」，把候选密码一次性存进去，再回来点这个按钮。",
                "empty_password_vault",
            )
            return
        started = 0
        for task in targets:
            try:
                self.ctx.task_center.resume(task["task_id"], {"temp_passwords": []})
                started += 1
            except Exception:  # noqa: BLE001
                pass
        prompts.notify_skip(
            self, self.ctx, "已重试",
            f"拿密码库里 {len(candidates)} 个候选，给 {started} 个任务重新试了一遍。\n\n"
            "跑完还停在「等待密码」，就说明这些候选都不对——换一批候选再点一次即可。",
            "vault_retry_info",
        )
        self.refresh()

    def _act_on_selected(self) -> None:
        task = self._selected()
        if not task:
            return
        if task["status"] == TaskStatus.WAITING_PASSWORD:
            self._supply_password()
        elif task["status"] == TaskStatus.WAITING_CONFIRM:
            self.goto_confirm.emit()
        else:
            self._show_detail()

    def _show_detail(self) -> None:
        task = self._selected()
        if not task:
            return
        payload = task.get("payload") or {}
        lines = [
            f"任务 {task['task_id']}",
            f"状态：{task['status_label']}    进度：{task['progress']}%",
            f"说明：{task['message']}",
            f"源文件：{payload.get('source', '')}",
            f"阶段：{payload.get('phase', '')}",
            f"已入库：{payload.get('processed') and len(payload['processed']) or 0} 个文件",
            f"失败：{payload.get('failed') or '无'}",
            f"重复：{payload.get('duplicates') or '无'}",
            f"密码成功记录：{payload.get('archive_passwords') or '无'}",
            "",
            f"错误详情：\n{task['error'] or '无'}",
        ]
        QMessageBox.information(self, "任务详情", "\n".join(str(x) for x in lines))


# ================= 待确认 =================
class VersionComparePanel(QWidget):
    """版本差异逐版对比：每本书的每一版各占一行，勾书 → 点策略 → 一次把一堆版本定完。

    以前只能一本一本开窗看，453 本要点 453 次；这里把大小/字数/章节/末章全摊在表里，
    手动点「保留」也行，按「字数最多 / 文件最大 / 章节最多 / 更号最新」批量也行。
    """

    _loaded = Signal(int, object)
    _load_failed = Signal(int, str)
    _FILL_CHUNK = 600

    HEADERS = ["保留", "批量", "书名", "作者", "版本", "文件名", "大小", "字数", "章节", "最后章节", "差异说明", "查重"]
    AUTHOR_LABELS = {
        "": "全部",
        AUTHOR_STATE_SAME: "作者一致",
        AUTHOR_STATE_DIFFERENT: "作者不同",
        AUTHOR_STATE_UNKNOWN: "作者未知",
    }
    POLICIES = {
        "chars": "保留字数最多",
        "size": "保留文件最大",
        "chapter": "保留章节最多",
        "seq": "保留更新号最新",
    }

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.ctx = page.ctx
        self._rows: list[tuple[str, dict]] = []
        self._groups: dict[str, dict] = {}
        self._picked: dict[str, dict] = {}
        # 疑似重复组：勾中的候选可能不止一本，按 group_id → {book_id: file_id} 记
        self._keeps: dict[str, dict[str, str]] = {}
        self._source_books: list[dict] = []
        self._checked_groups: set[str] = set()
        self._check_rows: dict[int, str] = {}
        # 保留列整格可点：row → (group_id, book_id, file_id)
        self._keep_rows: dict[int, tuple[str, str, str]] = {}
        self._author_filter: str = ""       # "" 全部 / same / different / unknown
        self._author_counts: dict[str, int] = {}
        self._author_buttons: list[QPushButton] = []
        self._load_seq = 0
        self._loading = False
        self._render_token = 0
        self._render_sig = None
        self._pending_cells: list[tuple[int, dict, dict, dict]] = []
        self._bulk_restore = False
        self._dup_worker = None
        # 单本疑似重复组补进来的「书库对手」book_id：只用于比文件头，不参与批量应用
        self._dup_cross: dict[str, list[str]] = {}
        # 查重结论（group_id → {verdict, score, reason, …}），落盘后重开软件也还在
        self._dup_results: dict[str, dict] = self._load_dup_results()
        self._dup_stat = ""
        self._dup_filter = ""
        self._dup_view_hint = ""
        self._loaded.connect(self._on_loaded)
        self._load_failed.connect(self._on_load_failed)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        author_row = QHBoxLayout()
        author_row.setSpacing(6)
        author_label = QLabel("按作者分：")
        author_label.setObjectName("hint")
        author_row.addWidget(author_label)
        for key, text, tip_text in (
            ("", "全部", "不按作者筛选，显示全部版本/重复组"),
            (AUTHOR_STATE_SAME, "作者一致", "每个版本都能识别出作者且是同一个人，通常可直接比字数/大小/章节"),
            (AUTHOR_STATE_DIFFERENT, "作者不同", "同一组里出现不同作者（或有的版本作者缺失），需要逐版打开核对，别直接套批量策略"),
            (AUTHOR_STATE_UNKNOWN, "作者未知", "这一组所有版本都识别不出作者，需要打开看正文/文件名确认"),
        ):
            button = QPushButton(text)
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setProperty("cat", "true")
            button.setToolTip(tip_text)
            button.clicked.connect(lambda _checked=False, k=key: self._set_author_filter(k))
            author_row.addWidget(button)
            self._author_buttons.append(button)
        author_row.addStretch(1)
        root.addLayout(author_row)

        tools = QHBoxLayout()
        tools.setSpacing(6)

        def vsep() -> QFrame:
            """组与组之间的细竖线，比空一段间距更能看出分组。"""
            line = QFrame()
            line.setProperty("sep", "true")
            line.setFixedWidth(1)
            line.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
            return line

        def group_tag(text: str) -> QLabel:
            label = QLabel(text)
            label.setObjectName("groupTag")
            return label

        # ——— 组 1：勾选 ———
        tools.addWidget(group_tag("勾选"))
        self.select_all_btn = QPushButton("全选")
        self.select_all_btn.clicked.connect(lambda: self._set_all_checked(True))
        tools.addWidget(self.select_all_btn)
        self.select_none_btn = QPushButton("全不选")
        self.select_none_btn.clicked.connect(lambda: self._set_all_checked(False))
        tools.addWidget(self.select_none_btn)
        tools.addSpacing(4)
        tools.addWidget(vsep())
        tools.addSpacing(4)
        # ——— 组 2：批量策略（只改「保留」列，不立即删除）———
        tools.addWidget(group_tag("策略"))
        # 四个策略按钮并排会把这一行撑到 1300+，1200 宽窗口直接顶出屏幕；
        # 收进一个下拉，宽度从 4×90 变成 1×110。
        self.policy_btn = QPushButton("一键勾保留…")
        self.policy_btn.setToolTip(
            "按某一项自动勾「保留」，不直接删除；先勾「批量」只处理选中的组"
        )
        policy_menu = QMenu(self.policy_btn)
        for key, text, tip_text in (
            ("chars", "字数最多", "只把「保留」列勾到正文字数最多的一行，不直接删除"),
            ("size", "文件最大", "只勾文件字节数最大的一行，不直接删除（排版重的 epub 看这个）"),
            ("chapter", "章节最多", "只勾章节数最多的一行，不直接删除，通常也最全"),
            ("seq", "更号最新", "只勾「更N」最新的一行，不直接删除"),
        ):
            action = policy_menu.addAction(text)
            action.setToolTip(tip_text)
            action.triggered.connect(lambda _checked=False, k=key: self._apply_policy(k))
        self.policy_btn.setMenu(policy_menu)
        tools.addWidget(self.policy_btn)
        tools.addSpacing(10)
        self.local_only = QCheckBox("本地优先")
        self.local_only.setToolTip(
            "勾上（本地优先）：只归位本地文件、替换 ZIP、更新数据库，不消耗流量上传云端。\n"
            "处理完的书会标成「待上传」；周末连 Wi-Fi 后在「网盘账户」页点「上传全部待上传」集中传。\n"
            "不勾：保留版会立即上传云端，适合平时零星几本。"
        )
        try:
            self.local_only.setChecked(bool(self.ctx.config.get("version_local_only", True)))
        except Exception:  # noqa: BLE001
            self.local_only.setChecked(True)
        self.local_only.toggled.connect(self._remember_local_only)
        tools.addWidget(self.local_only)
        self.apply_btn = QPushButton("应用保留项")
        self.apply_btn.setObjectName("primary")
        self.apply_btn.setToolTip("按现在「保留」列的勾选执行；先勾「批量」再点策略按钮可只处理选中的组")
        self.apply_btn.clicked.connect(self._apply_current_picks)
        tools.addWidget(self.apply_btn)
        tools.addSpacing(4)
        tools.addWidget(vsep())
        tools.addSpacing(4)
        # ——— 组 3：查重动作 ———
        tools.addWidget(group_tag("查重"))
        self.dup_scan_btn = QPushButton("扫书头判同书")
        self.dup_scan_btn.setToolTip(
            "读每一组候选的文件开头（先剥广告），比首章标题、开篇正文、对话人名和简介。\n"
            "判定同一本的组会自动勾好「最全的那一本」；判定不同书或不确定的组不动，等你自己看。"
        )
        self.dup_scan_btn.clicked.connect(self._scan_same_book)
        tools.addWidget(self.dup_scan_btn)
        self.dup_distinct_btn = QPushButton("确认不同书")
        self.dup_distinct_btn.setToolTip(
            "把勾中的「疑似重复」组认定为同名但不同的书：记下来以后不再扫到一起，\n"
            "清掉查重原因放回书库。判成「读不准」「同书」的组不会被处理。"
        )
        self.dup_distinct_btn.clicked.connect(self._confirm_distinct_groups)
        tools.addWidget(self.dup_distinct_btn)
        # ——— 组 4：只看某一类结论（单独一行，互斥，选中给颜色）———
        dup_row = QHBoxLayout()
        dup_row.setSpacing(6)
        dup_row.addWidget(group_tag("只看"))
        self.dup_all_btn = QPushButton("全部")
        self.dup_all_btn.setCheckable(True)
        self.dup_all_btn.setChecked(True)
        self.dup_all_btn.setProperty("dupfilter", "all")
        self.dup_all_btn.setToolTip("不按查重结论筛选，显示全部待整理组；也是取消筛选的入口")
        self.dup_all_btn.clicked.connect(lambda: self._filter_by_dup(""))
        dup_row.addWidget(self.dup_all_btn)
        # 互斥按钮组：保证任何时候只有一项是选中态，不会出现两个都亮
        self.dup_group = QButtonGroup(self)
        self.dup_group.setExclusive(True)
        self.dup_group.addButton(self.dup_all_btn)
        self.dup_same_btn = QPushButton("同书")
        self.dup_same_btn.setCheckable(True)
        self.dup_same_btn.setProperty("dupfilter", "same")
        self.dup_same_btn.setToolTip(
            "只看判成「同一本书」的组，按相似度从低到高排（先看最不像的）。\n"
            "顺手勾上「批量」、「保留」按建议勾好；确认完点「应用保留项」一次处理。点「全部」取消筛选。"
        )
        self.dup_same_btn.clicked.connect(lambda: self._filter_by_dup("same"))
        dup_row.addWidget(self.dup_same_btn)
        self.dup_group.addButton(self.dup_same_btn)
        self.dup_diff_btn = QPushButton("不同书")
        self.dup_diff_btn.setCheckable(True)
        self.dup_diff_btn.setProperty("dupfilter", "diff")
        self.dup_diff_btn.setToolTip(
            "只看判成「不是同一本书」的组，并把组里每一本都勾成「保留」——\n"
            "点「应用保留项」等于确认它们各自是独立的书，全部回书库，不会被送回收站。"
        )
        self.dup_diff_btn.clicked.connect(lambda: self._filter_by_dup("diff"))
        dup_row.addWidget(self.dup_diff_btn)
        self.dup_group.addButton(self.dup_diff_btn)
        self.dup_mixed_btn = QPushButton("部分同")
        self.dup_mixed_btn.setCheckable(True)
        self.dup_mixed_btn.setProperty("dupfilter", "mixed")
        self.dup_mixed_btn.setToolTip(
            "只看「多本里只有两本同」的组。每组每一本都先勾成「保留」，不会误删；\n"
            "打开看过后把重复的那本取消勾，点「应用保留项」。"
        )
        self.dup_mixed_btn.clicked.connect(lambda: self._filter_by_dup("mixed"))
        dup_row.addWidget(self.dup_mixed_btn)
        self.dup_group.addButton(self.dup_mixed_btn)
        self.dup_unsure_btn = QPushButton("读不准")
        self.dup_unsure_btn.setCheckable(True)
        self.dup_unsure_btn.setProperty("dupfilter", "unsure")
        self.dup_unsure_btn.setToolTip(
            "只看判不出来的组（文件读不到、开头是书站导航）。同样默认每本都保留，\n"
            "人工看过再把重复的取消勾，点「应用保留项」。"
        )
        self.dup_unsure_btn.clicked.connect(lambda: self._filter_by_dup("unsure"))
        dup_row.addWidget(self.dup_unsure_btn)
        self.dup_group.addButton(self.dup_unsure_btn)
        dup_row.addSpacing(6)
        self.dup_filter_hint = QLabel("")
        self.dup_filter_hint.setObjectName("groupTag")
        dup_row.addWidget(self.dup_filter_hint)
        dup_row.addStretch(1)
        # 打开选中版 / 拆成新书 / 重新载入 都是低频，收进「更多」：
        # 挤在这一行里会把 1200 宽窗口的右边顶出屏幕。
        self.more_btn = QPushButton("更多…")
        more_menu = QMenu(self.more_btn)
        open_action = more_menu.addAction("打开选中版")
        open_action.setToolTip("打开当前选中行的原文档；作者不同/未知的组就靠这个逐版核对")
        open_action.triggered.connect(self._open_selected_row)
        split_action = more_menu.addAction("把另一版拆成新书")
        split_action.setToolTip(
            "选中的这一组如果是「书名一样、其实是两本」，把其中一版拆成独立的书，"
            "原书保留当前版，两本共存；只支持还没上传/归档的本地候选版"
        )
        split_action.triggered.connect(self._split_selected_version)
        split_all_action = more_menu.addAction("整组拆成独立书")
        split_all_action.setToolTip(
            "一个书名下挂了好几本不同的书（作者不一致、字数差两倍以上）时，"
            "保留当前版当原书，把其余每一版各自拆成一本独立书"
        )
        split_all_action.triggered.connect(self._split_group_into_books)
        more_menu.addSeparator()
        self.show_name_action = more_menu.addAction("显示文件名列")
        self.show_name_action.setCheckable(True)
        self.show_name_action.setChecked(False)
        self.show_name_action.setToolTip(
            "文件名默认藏起来：1280 宽的窗口里 11 列根本放不下，"
            "「差异说明」会被挤成一条缝。要认具体文件时再打开，鼠标停在「版本」上也能看到文件名。"
        )
        self.show_name_action.toggled.connect(
            lambda on: self.table.setColumnHidden(5, not on)
        )
        self.refresh_btn = more_menu.addAction("重新载入")
        self.refresh_btn.triggered.connect(self.reload)
        self.more_btn.setMenu(more_menu)
        tools.addWidget(self.more_btn)
        tools.addStretch(1)
        root.addLayout(tools)
        root.addLayout(dup_row)
        # 汇总文字单独一行：塞在按钮行末尾会把版本面板的最小宽度撑到 800+，
        # 待确认页外层就会横向滚动，表格右边那条竖向滚动条又被推到窗口外。
        self.summary = QLabel("")
        self.summary.setObjectName("hint")
        self.summary.setWordWrap(True)
        self.summary.setMinimumWidth(0)
        root.addWidget(self.summary)

        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setToolTip(
            "双击一行 = 临时打开这一版正文（归档版会从 ZIP 解到临时目录）；"
            "勾「批量」才参与策略，策略只改「保留」项，不会马上删东西。"
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        for col in (0, 1, 4, 6, 7, 8):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        # 文件名固定宽，剩下的全给「差异说明」——它才是这页要看的东西
        header.setSectionResizeMode(5, QHeaderView.Interactive)
        header.setSectionResizeMode(10, QHeaderView.Stretch)
        header.setSectionResizeMode(11, QHeaderView.ResizeToContents)
        self.table.setColumnWidth(2, 110)
        self.table.setColumnWidth(3, 90)
        self.table.setColumnWidth(5, 170)
        self.table.setColumnWidth(9, 100)
        # 文件名默认不显示（见「更多 → 显示文件名列」）
        self.table.setColumnHidden(5, True)
        self.table.cellDoubleClicked.connect(self._open_row_file)
        self.table.cellClicked.connect(self._on_version_cell_clicked)
        root.addWidget(self.table, 1)

    # ---------- 载入 ----------
    def reload(self) -> None:
        # 版本表 1000+ 组、2500+ 行，查库和建表都在主线程做会卡住窗口。
        # 查询放后台线程，表格按 300 行一批往事件循环里塞，点按钮马上有反馈。
        self._load_seq += 1
        seq = self._load_seq
        self._loading = True
        self._render_token += 1
        self._pending_cells = []
        self.summary.setText("正在读取版本数据…")
        self.refresh_btn.setEnabled(False)
        for button in self._author_buttons:
            button.setEnabled(False)
        self.table.setEnabled(False)
        threading.Thread(
            target=self._load_worker, args=(seq,), name="version-compare-load", daemon=True
        ).start()

    def _load_worker(self, seq: int) -> None:
        try:
            active_ids = self.ctx.version_update.active_book_ids()
            rows = self.ctx.library.version_pending_books(exclude_book_ids=active_ids)
        except Exception as exc:  # noqa: BLE001
            self._load_failed.emit(seq, str(exc))
            return
        self._loaded.emit(seq, rows)

    def _source_sig(self) -> tuple:
        books = self._source_books
        try:
            stamp = self.ctx.library._db_stamp()
        except Exception:  # noqa: BLE001
            stamp = None
        return (
            stamp,
            len(books),
            sum(len(b.get("files") or ()) for b in books),
            books[0].get("group_id") if books else "",
            books[-1].get("group_id") if books else "",
            self._author_filter,
            getattr(self.page, "_active_cat", None),
            self._dup_filter,
        )

    def _on_loaded(self, seq: int, rows: object) -> None:
        if seq != self._load_seq:
            return
        self._loading = False
        self._source_books = list(rows or [])
        # 重新载入/切回版本视图时不要清空手工勾选和「保留」选择；
        # 只在 _finish_render 里丢掉已经不在当前结果中的组。
        self.refresh_btn.setEnabled(True)
        for button in self._author_buttons:
            button.setEnabled(True)
        self.table.setEnabled(True)
        if self._source_sig() == self._render_sig and self.table.rowCount():
            # 数据没变（比如从列表切回来）：保留现有表格和勾选，不再重填 460 行
            self._update_summary()
            return
        self._render()

    def _on_load_failed(self, seq: int, message: str) -> None:
        if seq != self._load_seq:
            return
        self._loading = False
        self.table.setEnabled(True)
        self.refresh_btn.setEnabled(True)
        for button in self._author_buttons:
            button.setEnabled(True)
        self.summary.setText(f"读取版本数据失败：{message}")

    def _render(self) -> None:
        books = [
            book for book in self._source_books
            if not self._author_filter or book.get("author_state") == self._author_filter
        ]
        # 顶部「原因」chips 是筛整页的：选了版本差异就只摊版本组，选疑似重复只摊重复组。
        # 以前这里完全不理 chips，点哪个都还是全表 638 组，看着像筛选没生效。
        cat = getattr(self.page, "_active_cat", None)
        if cat == CATEGORY_VERSION:
            books = [b for b in books if (b.get("kind") or "versions") == "versions"]
        elif cat == CATEGORY_SAME:
            books = [b for b in books if b.get("kind") == "duplicates"]
        elif cat:
            books = []
        if self._dup_filter:
            wanted = self._dup_filter
            filtered = []
            for book in books:
                result = self._dup_verdict(book.get("group_id") or "", book)
                if result and result.get("verdict") == wanted:
                    filtered.append((book, result.get("score") or 0))
            if filtered or not books:
                filtered.sort(key=lambda pair: pair[1])
                books = [pair[0] for pair in filtered]
            else:
                # 「只看同书/不同书」是上一批数据的筛选；这批新组里没有对应的，
                # 继续筛只会得到一张空表（用户看到的就是「有数没东西」），直接退回全部。
                self._dup_filter = ""
                self.dup_same_btn.setChecked(False)
                self.dup_diff_btn.setChecked(False)
                self._dup_view_hint = (
                    "上次「只看同书/不同书」在这批数据里已经没剩组了，已自动恢复显示全部；"
                    "要再筛请重新点按钮"
                )
        # 疑似重复只剩一本（对手在书库）时，把书库那本的当前版也摊进来对比，
        # 否则点「疑似重复」只看到一行，根本没东西可比。这些行是只读的：
        # 不出现保留勾、也不写进 book_ids，应用保留项不可能动到书库。
        expanded = []
        for book in books:
            if (book.get("kind") == "duplicates"
                    and len(book.get("book_ids") or []) == 1):
                pending_id = book["book_ids"][0]
                extra = []
                for other_id in self.ctx.library.same_title_candidates(pending_id, limit=20):
                    for item in self.ctx.library.book_file_rows(other_id):
                        item = dict(item)
                        item["readonly"] = True
                        extra.append(item)
                if extra:
                    book = dict(book)
                    book["files"] = list(book["files"]) + extra
                    book["cross_library"] = True
            expanded.append(book)
        books = expanded
        self._render_token += 1
        token = self._render_token
        self._rows = []
        self._groups = {}
        self._pending_cells = []
        self._check_rows = {}
        self._keep_rows = {}
        total = sum(len(b["files"]) for b in books)
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(0)
            self.table.setRowCount(total)
            # 换一批数据就回到顶部：否则沿用上次的滚动位置，第一组会被截掉半行
            self.table.scrollToTop()
        finally:
            self.table.setUpdatesEnabled(True)
        row = 0
        for book in books:
            group_id = book.get("group_id") or book["book_id"]
            group = {
                "group_id": group_id,
                "kind": book.get("kind") or "versions",
                "book": book,
                "radios": [],
                "checks": [],
                "check": None,
                "first_row": row,
                "buttons": QButtonGroup(self),
            }
            group["buttons"].setExclusive(True)
            self._groups[group_id] = group
            for file_row in book["files"]:
                self._rows.append((group_id, file_row))
                self._pending_cells.append((row, book, file_row, group))
                row += 1
        self._refresh_author_buttons()
        self.summary.setText(f"正在填充表格 0/{total} 行…")
        self.table.setEnabled(False)
        self._render_sig = self._source_sig()
        self._fill_chunk(token, 0)

    def _fill_chunk(self, token: int, offset: int) -> None:
        if token != self._render_token:
            return
        total = len(self._pending_cells)
        end = min(offset + self._FILL_CHUNK, total)
        self.table.setUpdatesEnabled(False)
        try:
            for row, book, file_row, group in self._pending_cells[offset:end]:
                self._fill_version_row(row, book, file_row, group)
        finally:
            self.table.setUpdatesEnabled(True)
        if end < total:
            self.summary.setText(f"正在填充表格 {end}/{total} 行…")
            QTimer.singleShot(0, lambda: self._fill_chunk(token, end))
            return
        self._finish_render()

    def _finish_render(self) -> None:
        loaded_ids = set(self._groups)
        self._checked_groups &= loaded_ids
        self._picked = {gid: value for gid, value in self._picked.items() if gid in loaded_ids}
        self._keeps = {gid: value for gid, value in self._keeps.items() if gid in loaded_ids}
        self._bulk_restore = True
        try:
            for group_id, group in self._groups.items():
                if group["check"] and group_id in self._checked_groups:
                    group["check"].setChecked(True)
                if group["kind"] == "duplicates":
                    self._restore_keeps(group_id, group)
                    continue
                if group["radios"]:
                    # 默认留当前版；重新过滤后尽量恢复之前选中的那一版。
                    wanted = (self._picked.get(group_id) or {}).get("file_id")
                    chosen = next((radio for fid, radio in group["radios"] if fid == wanted), None)
                    (chosen or group["radios"][0][1]).setChecked(True)
        finally:
            self._bulk_restore = False
        self.table.setEnabled(True)
        self._refresh_author_buttons()
        self._refresh_dup_cells()
        self._recount_dup()
        self._update_summary()

    def _recount_dup(self) -> None:
        counts = {"same": 0, "diff": 0, "mixed": 0, "unsure": 0}
        for book in self._source_books:
            if (book.get("kind") or "versions") != "duplicates":
                continue
            result = self._dup_verdict(book.get("group_id") or "", book)
            if not result:
                continue
            verdict = result.get("verdict") or "unsure"
            counts[verdict if verdict in counts else "unsure"] += 1
        if any(counts.values()):
            self._dup_stat = (
                f"查重：同书 {counts['same']} 组"
                f" / 不同书 {counts['diff']} 组"
                f" / 部分同 {counts['mixed']} 组"
                f" / 读不准 {counts['unsure']} 组"
            )
        else:
            self._dup_stat = ""
        self._refresh_dup_filter_buttons()

    def _refresh_dup_filter_buttons(self) -> None:
        counts = {"same": 0, "diff": 0, "mixed": 0, "unsure": 0}
        for book in self._source_books:
            result = self._dup_verdict(book.get("group_id") or "", book)
            if result and result.get("verdict") in counts:
                counts[result["verdict"]] += 1
        for button, key, label in (
            (self.dup_same_btn, "same", "同书"),
            (self.dup_diff_btn, "diff", "不同书"),
            (self.dup_mixed_btn, "mixed", "部分同"),
            (self.dup_unsure_btn, "unsure", "读不准"),
        ):
            button.setText(f"{label} {counts[key]}" if counts[key] else label)
        total = sum(counts.values())
        self.dup_all_btn.setText(f"全部 {total}" if total else "全部")
        self.dup_all_btn.setChecked(not self._dup_filter)

    def _filter_by_dup(self, mode: str) -> None:
        """「只看」单选：筛选 + 勾批量 + 摆好保留，随后直接「应用保留项」。

        五个按钮互斥（QButtonGroup），点「全部」= 清筛选；不做“再点一次取消”，
        避免出现两个按钮同时亮着的歧义。
        """
        new_mode = mode or ""
        self._dup_filter = new_mode
        for button, key in (
            (self.dup_same_btn, "same"),
            (self.dup_diff_btn, "diff"),
            (self.dup_mixed_btn, "mixed"),
            (self.dup_unsure_btn, "unsure"),
        ):
            button.setChecked(new_mode == key)
        self.dup_all_btn.setChecked(not new_mode)
        if hasattr(self, "dup_filter_hint"):
            self.dup_filter_hint.setText("" if not new_mode else "点「全部」取消筛选")
        labels = {"same": "同一本书", "diff": "不同书", "mixed": "部分同", "unsure": "读不准"}
        if not new_mode:
            self._dup_view_hint = ""
            self._render()
            return
        targets = {}
        for book in self._source_books:
            group_id = book.get("group_id") or ""
            result = self._dup_verdict(group_id, book)
            if result and result.get("verdict") == new_mode:
                targets[group_id] = book
        if not targets:
            label = labels[new_mode]
            QMessageBox.information(
                self, f"只看{label}",
                f"现在还没有判成「{label}」的组。先点「扫书头判同书」跑一遍。",
            )
            self._dup_filter = ""
            for button in (self.dup_same_btn, self.dup_diff_btn,
                           self.dup_mixed_btn, self.dup_unsure_btn):
                button.setChecked(False)
            self.dup_all_btn.setChecked(True)
            if hasattr(self, "dup_filter_hint"):
                self.dup_filter_hint.setText("")
            return
        self._checked_groups = set(targets)
        if new_mode in ("diff", "mixed", "unsure"):
            # 判不同书 / 部分同 / 读不准：每本候选都先算「保留」，
            # 应用后谁都不会进回收站，要删哪本由人取消勾。
            for group_id, book in targets.items():
                keeps: dict[str, str] = {}
                for item in book.get("files") or []:
                    book_id = item.get("book_id") or ""
                    if not book_id:
                        continue
                    current = keeps.get(book_id)
                    if current is None:
                        keeps[book_id] = item.get("file_id") or ""
                        continue
                    old = next((f for f in book["files"] if f.get("file_id") == current), {})
                    if (item.get("chars") or 0) > (old.get("chars") or 0):
                        keeps[book_id] = item.get("file_id") or ""
                self._keeps[group_id] = keeps
        self._render()
        mode_text = new_mode and labels[new_mode]
        if new_mode == "same":
            advice = "「保留」按建议勾好，核对后点「应用保留项」。"
        else:
            advice = "每组每一本都先勾成「保留」；看过之后把重复的那本取消勾，再点「应用保留项」。"
        self._dup_view_hint = f"只看{mode_text}：{len(targets)} 组，已全部勾上「批量」；{advice}"
        self._update_summary()

    def _restore_keeps(self, group_id: str, group: dict) -> None:
        """疑似重复组：先把默认/上次勾中的候选摆好，再按记录恢复勾选。

        默认只留最全的那一本（各自按当前版或字数最多定版），其余候选默认为不勾；
        需要把同名但确实是另一本书的候选一并留下时，直接再勾上它即可（可多选）。
        """
        keeps = self._keeps.get(group_id)
        if not keeps:
            best_of_book = {}
            files = group["book"].get("files") or []
            for book_id in (group["book"].get("book_ids") or []):
                rows = [f for f in files if f.get("book_id") == book_id]
                if not rows:
                    continue
                best_of_book[book_id] = max(
                    rows, key=lambda f: (bool(f.get("is_current")), f.get("chars") or 0),
                )
            keeps = {}
            if best_of_book:
                top_book, top_file = max(
                    best_of_book.items(),
                    key=lambda item: (item[1].get("chars") or 0, bool(item[1].get("is_current"))),
                )
                keeps[top_book] = top_file["file_id"]
            self._keeps[group_id] = keeps
        for book_id, file_id, box in group["checks"]:
            box.blockSignals(True)
            box.setChecked(keeps.get(book_id) == file_id)
            box.blockSignals(False)

    def _on_keep_book(self, group_id: str, book_id: str, file_id: str, checked: bool) -> None:
        """疑似重复组里勾/取消勾一本候选；同一本候选只允许勾一版。"""
        keeps = self._keeps.setdefault(group_id, {})
        group = self._groups.get(group_id) or {}
        if checked:
            for other_book, other_file, box in group.get("checks") or []:
                if other_book == book_id and other_file != file_id and box.isChecked():
                    box.blockSignals(True)
                    box.setChecked(False)
                    box.blockSignals(False)
            keeps[book_id] = file_id
        elif keeps.get(book_id) == file_id:
            keeps.pop(book_id, None)
        if not self._bulk_restore:
            self._update_summary()

    # ---------- 查重结论（列 + 落盘） ----------
    def _dup_result_path(self):
        return self.ctx.config.db_path.parent / "dup_scan_result.json"

    def _load_dup_results(self) -> dict[str, dict]:
        import json

        try:
            with open(self._dup_result_path(), encoding="utf-8") as handle:
                data = json.load(handle)
        except Exception:  # noqa: BLE001 - 文件不存在/坏了就当没扫过
            return {}
        return data if isinstance(data, dict) else {}

    def _save_dup_results(self) -> None:
        import json

        try:
            with open(self._dup_result_path(), "w", encoding="utf-8") as handle:
                json.dump(self._dup_results, handle, ensure_ascii=False, indent=1)
        except Exception:  # noqa: BLE001 - 存不下来不影响本次结果展示
            pass

    DUP_LABELS = {
        "same": ("同书", "#DFF3E4", "#1B5E20"),
        "diff": ("不同书", "#ECECEC", "#4A4A4A"),
        "mixed": ("部分同", "#FFF4D6", "#7A5A00"),
        "unsure": ("读不准", "#FFE6D5", "#8A4B08"),
    }

    def _dup_verdict(self, group_id: str, book: dict | None = None) -> dict | None:
        """取这一组的查重结论；组里候选书变了（新增/换了版）就当没扫过。

        旧结论按 group_id 存，而 group_id 是「书名键」，同一书名后来多了新候选
        会复用同一个 id；不校验书 id 就会把上一批的结论挂到新组上。
        """
        result = self._dup_results.get(group_id)
        if not result:
            return None
        stored = result.get("books")
        if stored is None:
            return None                     # 老格式没有书 id，宁可不显示也不误挂
        current = (book or {}).get("book_ids")
        if current is None:
            group = self._groups.get(group_id)
            current = group["book"].get("book_ids") if group else None
        if current is not None and sorted(stored) != sorted(current):
            return None
        return result

    def _dup_cell_data(self, group_id: str) -> tuple[str, str, str, str]:
        """返回 文本 / 背景色 / 文字色 / 悬停说明。"""
        result = self._dup_verdict(group_id)
        if not result:
            return "—", "", "", "还没扫过这一组；点「扫书头判同书」"
        verdict = result.get("verdict") or "unsure"
        label, background, color = self.DUP_LABELS.get(verdict, self.DUP_LABELS["unsure"])
        score = result.get("score")
        text = f"{label} {score:.2f}" if isinstance(score, (int, float)) and verdict == "same" else label
        lines = [f"查重结论：{label}"]
        if result.get("reason"):
            lines.append(result["reason"])
        for pair in (result.get("pairs") or [])[:4]:
            lines.append(f"· {pair.get('verdict')}：{pair.get('reason')}")
        if result.get("error"):
            lines.append(f"· 出错：{result['error']}")
        return text, background, color, "\n".join(lines)

    def _paint_dup_cell(self, item, group_id: str) -> None:
        text, background, color, tooltip = self._dup_cell_data(group_id)
        item.setText(text)
        item.setToolTip(tooltip)
        if background:
            item.setBackground(QColor(background))
            item.setForeground(QColor(color))

    def _refresh_dup_cells(self) -> None:
        column = len(self.HEADERS) - 1
        for group_id, group in self._groups.items():
            item = self.table.item(group.get("first_row", -1), column)
            if item is not None:
                self._paint_dup_cell(item, group_id)

    def _confirm_distinct_groups(self) -> None:
        """勾中的疑似重复组：认定成「同名但不同的书」，清查重原因放回书库。

        判成「读不准」的组一律不动（用户还没核过）；判成「同书」的组也不动——
        那种要选保留哪一版，走「应用保留项」。
        """
        checked = self._checked_books()
        candidates = checked or list(self._groups.keys())
        targets: list[str] = []
        skipped_unsure = skipped_same = 0
        for group_id in candidates:
            group = self._groups.get(group_id)
            if not group or group["kind"] != "duplicates":
                continue
            verdict = (self._dup_results.get(group_id) or {}).get("verdict")
            if verdict == "unsure":
                skipped_unsure += 1
                continue
            if verdict == "same":
                skipped_same += 1
                continue
            targets.append(group_id)
        if not targets:
            QMessageBox.information(
                self, "确认不同书",
                "没有可认定的组。\n"
                f"读不准 {skipped_unsure} 组、判成同书 {skipped_same} 组都没动；"
                "先勾「批量」选中要认定的疑似重复组。",
            )
            return
        book_ids: list[str] = []
        for group_id in targets:
            book_ids.extend(self._groups[group_id]["book"].get("book_ids") or [])
            book_ids.extend((self._dup_results.get(group_id) or {}).get("cross") or [])
        if QMessageBox.question(
            self, "确认不同书",
            f"把勾中的 {len(targets)} 组（{len(set(book_ids))} 本）认定为同名但不同的书？\n\n"
            "· 记下「不同书」关系，以后查重不再凑到一起\n"
            "· 清掉查重原因，书回到书库；作者缺失等别的问题照旧留在待确认\n"
            "· 不删任何文件"
            + (f"\n· 另有读不准 {skipped_unsure} 组、同书 {skipped_same} 组不动" if skipped_unsure or skipped_same else ""),
        ) != QMessageBox.Yes:
            return
        result = self.ctx.library.confirm_distinct(book_ids)
        moved = 0
        for book_id in result["released"]:
            try:
                self.ctx.library.finalize_files(book_id, self.ctx.safety, self.ctx.library_root)
                moved += 1
            except Exception as exc:  # noqa: BLE001
                logging.getLogger("novelcloud").warning("确认不同书后归位失败 %s: %s", book_id, exc)
        self.refresh(force=True)
        QMessageBox.information(
            self, "确认不同书",
            f"已认定 {len(result['books'])} 本：新增不同书记录 {result['pairs']} 对，"
            f"放回书库 {len(result['released'])} 本"
            + (f"，还有别的原因留在待确认 {len(result['blocked'])} 本" if result["blocked"] else "")
            + (f"。\n归位改名 {moved} 本。" if moved else "。"),
        )

    def _scan_same_book(self) -> None:
        """扫每组候选的文件头，判是不是同一本书；判定的组直接勾好最全那本。"""
        groups = []
        self._dup_cross: dict[str, list[str]] = {}
        for group_id, group in self._groups.items():
            if group.get("kind") != "duplicates":
                continue
            ids = list(group["book"].get("book_ids") or [])
            if not ids:
                continue
            if len(ids) == 1:
                # 待确认里只剩一本，对手多半在书库（库里那本没作者，被判成同名不同作者）。
                partners = self.ctx.library.same_title_candidates(ids[0])
                if partners:
                    ids.extend(partners)
                    self._dup_cross[group_id] = partners
            if len(ids) > 1:
                groups.append((group_id, ids))
        if not groups:
            QMessageBox.information(
                self, "扫书头判同书",
                "当前没有可对比的多本候选组。\n"
                "「疑似重复」里如果只剩单独一本，说明对手已被认定成不同书或已经处理掉了，"
                "可以先看表里的差异说明。",
            )
            return
        if self._dup_worker is not None and self._dup_worker.isRunning():
            QMessageBox.information(self, "扫书头判同书", "上一轮还在扫，等它跑完。")
            return
        self.dup_scan_btn.setEnabled(False)
        self.summary.setText(f"正在读 {len(groups)} 组候选的文件头判同书…")
        self._dup_worker = _DupScanWorker(self.ctx, groups, self)
        self._dup_worker.progress.connect(lambda msg: self.summary.setText(msg))
        self._dup_worker.finished_with.connect(self._on_dup_scan_done)
        self._dup_worker.start()

    def _on_dup_scan_done(self, results: list[dict]) -> None:
        self.dup_scan_btn.setEnabled(True)
        same = diff = unsure = 0
        same_titles: list[str] = []
        diff_titles: list[str] = []
        for result in results:
            group = self._groups.get(result.get("group_id") or "")
            if group is None:
                continue
            title = group["book"].get("title") or ""
            verdict = result.get("overall")
            score = max((p.get("score") or 0) for p in (result.get("pairs") or [])) if result.get("pairs") else 0
            reason = ""
            if result.get("pairs"):
                reason = result["pairs"][0].get("reason") or ""
            self._dup_results[group["group_id"]] = {
                "verdict": verdict,
                "score": score,
                "reason": reason,
                "pairs": result.get("pairs") or [],
                "error": result.get("error") or "",
                "title": title,
                "books": sorted(group["book"].get("book_ids") or []),
                "cross": list(self._dup_cross.get(group["group_id"], [])),
            }
            if verdict == "same":
                same += 1
                same_titles.append(title)
                files = group["book"].get("files") or []
                by_book: dict[str, dict] = {}
                for item in files:
                    book_id = item.get("book_id") or ""
                    if not book_id:
                        continue
                    if book_id not in by_book or (
                        (item.get("chars") or 0) > (by_book[book_id].get("chars") or 0)
                    ):
                        by_book[book_id] = item
                if not by_book:
                    continue
                top_book, top_file = max(
                    by_book.items(),
                    key=lambda kv: (kv[1].get("chars") or 0, bool(kv[1].get("is_current"))),
                )
                self._keeps[group["group_id"]] = {top_book: top_file.get("file_id") or ""}
                self._restore_keeps(group["group_id"], group)
            elif verdict == "diff":
                diff += 1
                diff_titles.append(title)
            else:
                unsure += 1
        self._save_dup_results()
        self._refresh_dup_cells()
        self._dup_stat = f"查重：同书 {same} 组 / 不同书 {diff} 组 / 读不准 {unsure} 组"
        self._update_summary()
        message = (
            f"扫完 {len(results)} 组：\n\n"
            f"· 判定「同一本书」{same} 组 —— 已按最全的一本勾好，核对后点「应用保留项」即可\n"
            f"· 判定「不是同一本」{diff} 组 —— 这一组里其实是不同的书，勾选没动\n"
            f"· 读不准 {unsure} 组 —— 文件读不到或开头全是广告，勾选没动\n"
            f"\n结论已写进表格最后一列「查重」，鼠标停上去能看每一对的依据；关掉软件重开也还在。\n"
        )
        if same_titles[:3]:
            message += "\n判同示例：" + "、".join(t[:16] for t in same_titles[:3])
        if diff_titles[:3]:
            message += "\n判异示例：" + "、".join(t[:16] for t in diff_titles[:3])
        QMessageBox.information(self, "扫书头判同书", message)

    def _refresh_author_buttons(self) -> None:
        total = len(self._source_books)
        counts = {"": total}
        for book in self._source_books:
            state = book.get("author_state") or AUTHOR_STATE_UNKNOWN
            counts[state] = counts.get(state, 0) + 1
        self._author_counts = counts
        for key, button in zip(self.AUTHOR_LABELS.keys(), self._author_buttons):
            button.setText(f"{self.AUTHOR_LABELS[key]} {counts.get(key, 0)}")
            button.setChecked((self._author_filter or "") == key)

    def _set_author_filter(self, key: str) -> None:
        if self._loading:
            return
        # 再点一次当前分类 = 回到全部，和待确认中心的分类按钮习惯一致。
        self._author_filter = "" if (key and self._author_filter == key) else key
        self._render()

    def _fill_version_row(self, row: int, book: dict, file_row: dict, group: dict) -> None:
        # 直接把单选/复选控件放进单元格，不再套 QWidget+QHBoxLayout。
        # 一版一行动辄两千多行，省掉两层容器和布局后打开速度提升很明显。
        readonly = bool(file_row.get("readonly"))
        if readonly:
            # 书库对手：只摆出来看，不给勾选，避免被「应用保留项」当成待定版处理
            cell = QTableWidgetItem("库")
            cell.setTextAlignment(Qt.AlignCenter)
            cell.setToolTip("书库里的同名书，只用于对比；要动它请去书库")
            self.table.setItem(row, 0, cell)
        elif group["kind"] == "duplicates":
            # 疑似重复组里可能一本自己有多个版本、另一本才是撞名的不同书，
            # 单选只能留一本会把该留的也送进回收站，所以这里用复选框：勾几本留几本。
            radio = QCheckBox()
            radio.setToolTip("勾上 = 留下这一本；同一本候选只能勾一版，没勾的候选整本进回收站")
            radio.toggled.connect(
                lambda checked, gid=group["group_id"], bid=file_row["book_id"],
                fid=file_row["file_id"]: self._on_keep_book(gid, bid, fid, checked)
            )
            radio.clicked.connect(lambda _checked=False, r=row: self.table.setCurrentCell(r, 0))
            group["checks"].append((file_row["book_id"], file_row["file_id"], radio))
        else:
            radio = QRadioButton()
            radio.setToolTip("点这里 = 这本书保留这一版")
            group["buttons"].addButton(radio)
            radio.toggled.connect(
                lambda checked, gid=group["group_id"], bid=file_row["book_id"],
                fid=file_row["file_id"]: self._on_pick(gid, bid, fid, checked)
            )
            # 点圆圈也要把当前行跟过去，否则「拆另一版」会拿到上一行的数据。
            radio.clicked.connect(lambda _checked=False, r=row: self.table.setCurrentCell(r, 0))
        if not readonly:
            # 圆圈本身只有 24px，撑满整格；别改 ::indicator 的样式，改了就丢原生对勾/圆点
            radio.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            radio.setCursor(Qt.PointingHandCursor)
            group["radios"].append((file_row["file_id"], radio))
            self._keep_rows[row] = (group["group_id"], file_row["book_id"], file_row["file_id"])
            self.table.setCellWidget(row, 0, radio)

        if row == group["first_row"]:
            check = BoxTick(size=22)
            check.setToolTip("勾上这本书，参与批量策略；可以只勾一部分，不必整批处理")
            self.table.setCellWidget(row, 1, check)
            group["check"] = check
            check.toggled.connect(
                lambda checked, gid=group["group_id"]: self._on_check(gid, checked)
            )
            # 整格都能点：方框控件本身已设透明穿透，点在哪都由表格的 cellClicked 接。
            hit = QTableWidgetItem("")
            hit.setToolTip("点这一格 = 勾上/取消这本书")
            self.table.setItem(row, 1, hit)
        # 同一组的每一行都映射到这本书，点错行也能勾上，不用对准第一行的小方框。
        self._check_rows[row] = group["group_id"]

        name = (file_row["current_name"] or (Path(file_row["path"]).name if file_row["path"] else "")
                or file_row["original_name"] or "—")
        if readonly:
            tag = "书库"
        elif file_row.get("tag"):
            tag = file_row["tag"]
        elif file_row["is_current"]:
            tag = "当前版"
        elif file_row["update_seq"]:
            tag = f"新版 更{file_row['update_seq']}"
        else:
            tag = "另一版"
        if file_row.get("archive_inner") and (
            not file_row.get("path") or file_row.get("local_state") in ("archived_deleted", "cleaned")
        ):
            tag = f"归档·{tag}"
        chars = file_row["chars"] or 0
        chapters = file_row["chapter_count"] or 0
        title_cell = ""
        if row == group["first_row"] or group["kind"] == "duplicates":
            title_cell = file_row.get("book_title") or book["title"]
        if group["kind"] == "duplicates":
            author_value = (file_row.get("book_author") or file_row.get("file_author") or "").strip()
        else:
            # 版本组必须显示这一版文件名自己的作者；拿整本 Book.author 会把组内差异抹平。
            author_value = (file_row.get("file_author") or "").strip()
        author_cell = author_value or "（未知）"
        compare_note = file_row["compare_note"]
        if not compare_note and group["kind"] == "duplicates":
            compare_note = f"同名候选；作者：{author_value or '未知'}"
        if (group["kind"] == "versions" and book.get("name_conflict")
                and row == group["first_row"]):
            # 同名不同作者 + 字数差两倍以上：多半是撞名的两本/三本书，
            # 一键定版会把别的书送进回收站，所以在第一行把话说明白。
            kinds = int(book.get("author_kinds") or 0)
            ratio = float(book.get("char_ratio") or 0)
            marker = (
                f"⚠ 疑似同名不同书：{kinds} 种作者、字数差 {ratio:g} 倍；"
                "别用一键定版，改用「更多 → 整组拆成独立书」"
            )
            compare_note = f"{marker}；{compare_note}" if compare_note else marker
        cells = [
            title_cell,
            author_cell,
            tag,
            name,
            human_size(file_row["size"]) if file_row["size"] else "—",
            f"{chars / 10000:.1f} 万字" if chars else "—",
            f"{chapters} 章" if chapters else "—",
            (file_row["last_chapter"] or "—")[:26],
            compare_note
            or ("（未解析）" if file_row["parse_state"] not in ("", "ok") else "—"),
        ]
        for offset, text in enumerate(cells, start=2):
            item = QTableWidgetItem(str(text))
            if offset == 2:
                # 书名悬停直接看正文开头 300 字，省得逐本点开
                item.setToolTip(self._head_tooltip(file_row, str(text)))
            else:
                # 文件名列默认藏起来，所以把文件名挂到「版本」的提示上
                item.setToolTip(f"{text}\n{name}" if offset == 4 else str(text))
            if offset == 2 and row == group["first_row"]:
                item.setData(Qt.UserRole, book["book_id"])
            self.table.setItem(row, offset, item)
        verdict_item = QTableWidgetItem("")
        if row == group["first_row"]:
            self._paint_dup_cell(verdict_item, group["group_id"])
        else:
            verdict_item.setToolTip("这一组的查重结论见本组第一行")
        self.table.setItem(row, len(self.HEADERS) - 1, verdict_item)
        self.table.setRowHeight(row, 24)

    # ---------- 交互 ----------
    _SITE_LINE_RE = re.compile(
        r"(作品编号|收藏到书柜|加入书柜|加入书架|投票|打赏|月票|最新章节|返回目录|"
        r"上一章|下一章|章节报错|安装客户端)"
    )

    @classmethod
    def _head_tooltip(cls, file_row: dict, title: str) -> str:
        """书名悬停：显示正文开头约 300 字（先剥站点广告/标签行），省得逐本点开。"""
        from html import escape

        raw = (file_row.get("head_sample") or "").strip()
        if not raw:
            return escape(title or "")
        try:
            raw = clean_head(raw)
        except Exception:  # noqa: BLE001 - 清理失败就按原样显示
            pass
        kept: list[str] = []
        for line in raw.replace("\r", "").split("\n"):
            line = re.sub(r"[ \t\u3000]+", " ", line).strip()
            if not line:
                continue
            if cls._SITE_LINE_RE.search(line):
                continue            # 书站导航/元信息，不是正文
            if ("/" in line and len(line) <= 60
                    and not re.search(r"[。！？，、…]", line)):
                continue            # 「原创 / 男男 / 现代 / 中H」这种标签行
            if (len(line) <= 40 and not re.search(r"[。！？，、…”]", line)
                    and re.fullmatch(r"[^\s]+(?: [^\s]+){2,}", line)):
                continue            # 空格分隔的标签行（原创 男男 现代 高H …）
            kept.append(line)
            if sum(len(x) for x in kept) >= 300:
                break
        text = "\n".join(kept)[:300]
        lines: list[str] = []
        for chunk in text.split("\n"):
            while len(chunk) > 42:
                lines.append(escape(chunk[:42]))
                chunk = chunk[42:]
            if chunk:
                lines.append(escape(chunk))
        body = "<br>".join(lines) or "（正文开头为空）"
        return f"<b>{escape(title or '')}</b><br><br>{body}"

    def _on_pick(self, group_id: str, book_id: str, file_id: str, checked: bool) -> None:
        if checked:
            self._picked[group_id] = {"book_id": book_id, "file_id": file_id}
            if not self._bulk_restore:
                self._update_summary()

    def _checked_books(self) -> list[str]:
        return [gid for gid, group in self._groups.items()
                if group["check"] is not None and group["check"].isChecked()]

    def _set_all_checked(self, value: bool) -> None:
        self._bulk_restore = True
        try:
            for group in self._groups.values():
                if group["check"] is not None:
                    group["check"].setChecked(value)
        finally:
            self._bulk_restore = False
        self._update_summary()

    def _on_version_cell_clicked(self, row: int, col: int) -> None:
        """点「批量」/「保留」列任意位置就切换勾选（小方圆点太难点中）。"""
        if col == 0:
            target = self._keep_rows.get(row)
            group = self._groups.get(target[0]) if target else None
            if not group:
                return
            _gid, book_id, file_id = target
            for _bid, fid, widget in (group.get("checks") or []) + (group.get("radios") or []):
                if fid == file_id:
                    widget.click()
                    self.table.setCurrentCell(row, 0)
                    return
            return
        if col != 1:
            return
        group_id = self._check_rows.get(row)
        if not group_id:
            return
        group = self._groups.get(group_id)
        check = group.get("check") if group else None
        if check is not None:
            check.setChecked(not check.isChecked())

    def _on_check(self, group_id: str, checked: bool) -> None:
        if checked:
            self._checked_groups.add(group_id)
        else:
            self._checked_groups.discard(group_id)
        if not self._bulk_restore:
            self._update_summary()

    def _update_summary(self) -> None:
        version_groups = sum(1 for g in self._groups.values() if g["kind"] == "versions")
        dup_groups = len(self._groups) - version_groups
        total_groups = len(self._source_books)
        visible = len(self._groups)
        scope = ""
        if self._author_filter:
            scope = f"当前「{self.AUTHOR_LABELS[self._author_filter]}」{visible} 组 / 全部 {total_groups} 组；"
        else:
            scope = f"共 {visible} 组、{len(self._rows)} 行；"
        kept_books = sum(len(self._keeps.get(gid) or {}) for gid, g in self._groups.items()
                         if g["kind"] == "duplicates")
        self.summary.setText(
            scope
            + f"版本差异 {version_groups} 组、疑似重复 {dup_groups} 组；"
            f"已勾选 {len(self._checked_books())} 组"
            + (f"（疑似重复共保留 {kept_books} 本，可只留一本或多本）" if dup_groups else "")
            + (f"；{self._dup_stat}" if self._dup_stat and dup_groups else "")
            + (f"；{self._dup_view_hint}" if self._dup_view_hint else "")
        )

    def _remember_local_only(self, checked: bool) -> None:
        """记住「本地优先」这个选择，下次打开还是上次的样子。"""
        try:
            self.ctx.config.set("version_local_only", bool(checked))
        except Exception:  # noqa: BLE001
            pass

    def _apply_policy(self, key: str) -> None:
        """策略按钮只负责把「保留」列勾到推荐行，不直接动文件。

        以前点「字数最多」会立刻弹窗问一次然后就把其余版本/重复书移走，
        用户来不及核对；现在改成先勾选，确认后由「应用保留项」统一执行。
        """
        label = self.POLICIES[key]
        ids = self._checked_books()
        if not ids:
            QMessageBox.information(
                self, label,
                "先在「批量」列勾上要处理的书（上面有「全选」），再点策略按钮。\n"
                "策略按钮只改「保留」列的选择，不会马上删东西；确认后点「应用保留项」。",
            )
            return
        skipped: list[str] = []
        applied: list[str] = []
        for group_id in ids:
            group = self._groups[group_id]
            if group["kind"] == "versions" and group["book"].get("name_conflict"):
                skipped.append(group["book"].get("title") or group_id)
                continue
            applied.append(group_id)
            files = group["book"]["files"]
            if group["kind"] == "duplicates":
                # 重复组用复选框：策略只决定每一本候选内部留哪一版，别的候选不动
                by_book: dict[str, list[dict]] = {}
                for file_row in files:
                    by_book.setdefault(file_row.get("book_id") or "", []).append(file_row)
                keeps = self._keeps.setdefault(group_id, {})
                self._bulk_restore = True
                try:
                    for book_id, rows in by_book.items():
                        if key == "size":
                            pick = max(rows, key=lambda f: (f["size"], f["chars"]))
                        elif key == "chapter":
                            pick = max(rows, key=lambda f: (f["chapter_count"], f["chars"]))
                        elif key == "seq":
                            pick = max(rows, key=lambda f: (f["update_seq"], f["chars"]))
                        else:
                            pick = max(rows, key=lambda f: (f["chars"], f["size"]))
                        if book_id in keeps:
                            keeps[book_id] = pick["file_id"]
                        for other_book, other_file, box in group["checks"]:
                            box.blockSignals(True)
                            box.setChecked(book_id in keeps and other_file == pick["file_id"])
                            box.blockSignals(False)
                finally:
                    self._bulk_restore = False
                continue
            if key == "size":
                best = max(files, key=lambda f: (f["size"], f["chars"], f["chapter_count"]))
            elif key == "chapter":
                best = max(files, key=lambda f: (f["chapter_count"], f["chars"], f["size"]))
            elif key == "seq":
                best = max(files, key=lambda f: (f["update_seq"], f["chars"], f["chapter_count"]))
            else:
                best = max(files, key=lambda f: (f["chars"], f["chapter_count"], f["size"]))
            self._picked[group_id] = {"book_id": best["book_id"], "file_id": best["file_id"]}
            self._bulk_restore = True
            try:
                for file_id, radio in group["radios"]:
                    radio.blockSignals(True)
                    radio.setChecked(file_id == best["file_id"])
                    radio.blockSignals(False)
            finally:
                self._bulk_restore = False
        self._update_summary()
        skip_note = ""
        if skipped:
            skip_note = (
                f" ｜ 跳过 {len(skipped)} 组同名不同书（{'、'.join(skipped[:3])}"
                + ("…" if len(skipped) > 3 else "")
                + "）：字数差 2 倍以上、作者也不一致，定版会把别的书移走，"
                "请用「更多 → 整组拆成独立书」"
            )
        if not applied:
            QMessageBox.information(
                self, label,
                f"勾的 {len(ids)} 组全是「同名不同书」，没有自动勾保留。\n\n"
                "这类组右上「差异说明」第一行有 ⚠ 标记：作者不一致、字数差两倍以上，"
                "多半是撞名的不同书。请用「更多 → 整组拆成独立书」，"
                "或逐版打开核对后再手动点保留。",
            )
            self.summary.setText(f"{self.summary.text()}{skip_note}")
            return
        self.summary.setText(
            f"{self.summary.text()} ｜ 已按「{label.replace('保留', '')}」勾好 {len(applied)} 组，"
            "核对后点「应用保留项」才会移动/删除" + skip_note
        )
        first = self._groups[applied[0]]
        item = self.table.item(first["first_row"], 2)
        if item is not None:
            self.table.scrollToItem(item, QAbstractItemView.PositionAtCenter)


    def _apply_current_picks(self) -> None:
        checked = self._checked_books()
        ids = checked or list(self._groups.keys())
        picks = []
        for group_id in ids:
            group = self._groups[group_id]
            if group["kind"] == "duplicates":
                keeps = self._keeps.get(group_id) or {}
                if not keeps:
                    continue            # 一本都没勾 = 这组先不动
                items = [{"book_id": book_id, "file_id": file_id}
                         for book_id, file_id in keeps.items()]
                first = items[0]
                picks.append({
                    "group_id": group_id,
                    "kind": "duplicates",
                    "title": group["book"].get("title") or "",
                    "book_id": first["book_id"],
                    "file_id": first["file_id"],
                    "keeps": items,
                    "book_ids": group["book"].get("book_ids") or [i["book_id"] for i in items],
                    "confirm_reason": group["book"].get("confirm_reason") or "",
                    "book_completion": group["book"].get("completion") or "",
                    "keep_is_current": True,
                    "cross": list((self._dup_results.get(group_id) or {}).get("cross") or []),
                })
                continue
            picked = self._picked.get(group_id)
            if not picked:
                continue
            keep_row = next(
                (f for f in group["book"].get("files") or [] if f.get("file_id") == picked["file_id"]),
                {},
            )
            picks.append({
                "group_id": group_id,
                "kind": group["kind"],
                "book_id": picked["book_id"],
                "file_id": picked["file_id"],
                "book_ids": group["book"].get("book_ids") or [picked["book_id"]],
                "confirm_reason": group["book"].get("confirm_reason") or "",
                "book_completion": group["book"].get("completion") or "",
                "keep_is_current": bool(keep_row.get("is_current")),
            })
        if not picks:
            QMessageBox.information(self, "应用保留项", "表里还没有可应用的保留项。")
            return
        scope = f"勾选的 {len(picks)} 组" if checked else f"全部 {len(picks)} 组"
        local_only = self.local_only.isChecked()
        version_line = (
            "· 版本差异：提交「仅本地」任务，只归位本地文件、替换 ZIP、更新数据库；"
            "云端不传，处理完标成「待上传」，周末再集中传"
            if local_only else
            "· 版本差异：提交后台「版本更新」任务，保留版上传云端、替换 ZIP，其余版本彻底删除"
        )
        warning = "" if checked else (
            "\n\n注意：你一组都没勾，这会处理表里全部可见组；"
            "想分批处理就先在「批量」列勾选。"
        )
        if QMessageBox.question(
            self, "应用保留项",
            f"按现在表里选中的「保留」行，处理{scope}：\n"
            + version_line + "\n"
            "· 疑似重复：勾中的候选（可以留多本）各自定版放行，没勾的候选整本移入回收站；"
            "对手在书库的同名书不算候选，不会被移入回收站\n"
            "· 版本更新任务可在任务中心看进度；疑似重复可恢复" + warning + "\n\n继续？",
        ) != QMessageBox.Yes:
            return
        self.page._apply_picks(picks, "按表内选中定版", skip_cloud=local_only)

    def _open_selected_row(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            QMessageBox.information(
                self, "打开选中版",
                "先在表里选一行（作者不同/未知的组建议逐版打开看正文）。",
            )
            return
        self._open_row_file(row, 0)

    def _open_row_file(self, row: int, _column: int = 0) -> None:
        if not (0 <= row < len(self._rows)):
            return
        _book_id, file_row = self._rows[row]
        path = Path(file_row["path"]) if file_row.get("path") else None
        if path is not None and path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
            return
        # 本地文件已归档/清理：从 ZIP 里临时解出来再打开，不改书库记录。
        archive_path = Path(file_row["archive_path"]) if file_row.get("archive_path") else None
        inner = file_row.get("archive_inner") or ""
        if archive_path is not None and inner and archive_path.exists():
            try:
                cache = Path(self.ctx.config.dir("temp")) / "归档阅读缓存"
                opened = self.ctx.archive.materialize(archive_path, inner, cache)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "打开原文档", f"归档条目临时解压失败：{exc}")
                return
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(opened)))
            return
        # 本地和归档都没有：再试云端副本（挂载盘优先，没有就走 WebDAV 下载一份临时副本）。
        cloud = (file_row.get("cloud_path") or "").strip("/")
        if cloud and self._open_cloud_document(cloud):
            return
        QMessageBox.information(
            self, "打开原文档",
            "这一版取不到正文了：本地文件已清掉，归档包里也没有这一条"
            + ("，云端副本也没能下载下来（原因见上一条提示）。" if cloud
               else "，云端也没有确认过这个文件。")
            + "\n\n这一版多半只能靠「保留哪一版」来定，正文是看不到了。",
        )

    def _open_cloud_document(self, cloud: str) -> bool:
        """从云端取一份临时副本打开；成功返回 True。"""
        cache = Path(self.ctx.config.dir("temp")) / "云端阅读缓存"
        cache.mkdir(parents=True, exist_ok=True)
        target = cache / Path(cloud).name
        mount = Path(self.ctx.config.cloudreve_mount_root) / cloud
        try:
            if mount.is_file():
                if not target.exists() or target.stat().st_size != mount.stat().st_size:
                    shutil.copy2(mount, target)
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
                return True
        except Exception:  # noqa: BLE001
            pass
        try:
            account = self.ctx.accounts.primary()
        except Exception:  # noqa: BLE001
            account = None
        if not account:
            return False
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            client = self.ctx.accounts.client(account["id"])
            client.download(cloud, target)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "打开原文档", f"云端副本下载失败：{exc}\n云端路径：{cloud}")
            return False
        finally:
            QApplication.restoreOverrideCursor()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        return True

    def _split_selected_version(self) -> None:
        """把选中组里的「另一版」拆成独立书，原书保留当前版。"""
        row = self.table.currentRow()
        selected_rows = sorted({item.row() for item in self.table.selectedItems()})
        if selected_rows:
            # 点单元格里的单选/复选框时，Qt 不一定会把 currentRow 移过去；
            # 以整行高亮选中的那一行为准，避免「点的是另一版，拆的却是当前版」。
            row = selected_rows[0]
        if row < 0 or row >= len(self._rows):
            QMessageBox.information(self, "拆成两本", "先在表里选中一本书的任意一版。")
            return
        group_id, file_row = self._rows[row]
        group = self._groups[group_id]
        if group["kind"] != "versions":
            QMessageBox.information(
                self, "拆成两本",
                "这里只能拆同一本书里的不同版本；「疑似重复」组请先用「应用保留项」处理，"
                "或到列表视图逐本确认。",
            )
            return
        files = group["book"].get("files") or []
        if len(files) < 2:
            QMessageBox.information(self, "拆成两本", "这一组只剩一版了，没有可拆的另一版。")
            return
        # 拆哪一版由弹窗里选；这里只给一个预选：优先用表格里选中的那一行，
        # 选中的那版拆不动（没有本地文件）时退到第一个可拆的版本。
        candidates = [f for f in files if f.get("path")]
        if not candidates:
            QMessageBox.information(
                self, "拆成两本",
                "这一组没有能拆的本地文件（都只剩云端/归档副本）；"
                "先把文件找回来，或只保留当前版。",
            )
            return
        preferred = next(
            (f["file_id"] for f in candidates if f.get("file_id") == file_row.get("file_id")),
            "",
        )
        if not preferred:
            preferred = next(
                (f["file_id"] for f in candidates if not f.get("is_current")),
                candidates[0]["file_id"],
            )
        dialog = SplitBookDialog(
            group["book"].get("title", ""), file_row.get("file_author") or "",
            group["book"].get("completion", "未知"), self,
            versions=files, split_file_id=preferred,
        )
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        split = next((f for f in files if f.get("file_id") == values["file_id"]), None)
        if split is None:
            QMessageBox.warning(self, "拆成两本", "没找到要拆的那一版，请重开这个窗口。")
            return
        retained = next(
            (f for f in files if f.get("file_id") == values.get("retained_file_id")), None,
        )
        retained_author = values.get("retained_author", "")
        try:
            result = self.ctx.library.split_version_into_book(
                group["book"].get("book_id", ""), split["file_id"],
                values["title"], values["author"], values["completion"],
                safety=self.ctx.safety, library_root=self.ctx.config.dir("library"),
                confirm_two_books=values.get("confirm_two_books", False),
                distinguish_tag=values.get("distinguish_tag", ""),
                retained_file_id=(retained or {}).get("file_id", ""),
                retained_author=retained_author,
                archive_service=self.ctx.archive,
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "拆分失败", str(exc))
            return
        if split.get("is_current") and retained:
            kept_text = (f"原书已改用「{retained.get('current_name') or retained.get('original_name') or '另一版'}」"
                         "作为当前版"
                         + (f"，作者改为“{retained_author}”" if retained_author else "") + "。")
        else:
            kept_text = "原书保留当前版。"
        tail = ("新书沿用原来的云端/ZIP 副本，不用重新上传归档。"
                if result.get("remote_only") else "新书还需要单独上传/归档。")
        QMessageBox.information(
            self, "已拆成两本",
            f"已把「{split.get('current_name') or split.get('original_name') or '这一版'}」"
            f"拆成新书《{result['title']}》：\n{result['path']}\n\n"
            f"{kept_text}两本现在独立存在；{tail}"
        )
        self.page.refresh()
        if self.page._mode == "version":
            self.reload()

    def _split_group_into_books(self) -> None:
        """一个书名下其实挂着好几本书：保留当前版当原书，其余每版各拆一本。

        「豢养」就是这种：4 版、3 个作者、字数从 1.3 万到 145 万。
        用一键定版会把另外三本移进回收站，只能逐版拆。
        """
        row = self.table.currentRow()
        selected_rows = sorted({item.row() for item in self.table.selectedItems()})
        if selected_rows:
            row = selected_rows[0]
        if row < 0 or row >= len(self._rows):
            QMessageBox.information(self, "整组拆成独立书", "先在表里选中这一组的任意一行。")
            return
        group_id, _row_file = self._rows[row]
        group = self._groups[group_id]
        if group["kind"] != "versions":
            QMessageBox.information(
                self, "整组拆成独立书",
                "「疑似重复」组本来就是多本独立的书，不用拆；"
                "在每组里点一个「保留」，再点「应用保留项」就行。",
            )
            return
        book = group["book"]
        files = list(book.get("files") or [])
        if len(files) < 2:
            QMessageBox.information(self, "整组拆成独立书", "这一组只剩一版了，没什么可拆的。")
            return
        current = next((f for f in files if f.get("is_current")), None)
        if current is None:
            current = max(files, key=lambda f: (f.get("chars") or 0))
        movers = [f for f in files if f.get("file_id") != current.get("file_id")]
        if not movers:
            QMessageBox.information(self, "整组拆成独立书", "没有别的版本可拆。")
            return
        kinds = int(book.get("author_kinds") or 0)
        ratio = float(book.get("char_ratio") or 0)
        keep_name = current.get("current_name") or current.get("original_name") or "当前版"
        if QMessageBox.question(
            self, "整组拆成独立书",
            f"《{book.get('title') or ''}》这一组有 {len(files)} 版"
            + (f"、{kinds} 种作者" if kinds else "")
            + (f"、字数差 {ratio:g} 倍" if ratio else "") + "。\n\n"
            f"原书保留「{keep_name}」，其余 {len(movers)} 版各自拆成一本独立书"
            "（作者优先取文件名里的作者，认不出就留空）。\n"
            "拆完这一组就不再算「版本差异」，会从待整理里消失；文件不删、只改名挪位置。继续？",
        ) != QMessageBox.Yes:
            return
        title = book.get("title") or ""
        completion = book.get("completion") or "未知"
        book_author = book.get("author") or ""
        done, failed = [], []
        for index, item in enumerate(movers, 1):
            author = (item.get("file_author") or "").strip()
            # 拆出来如果还是同名同作者（含都为空），必须给区分标记，否则
            # 本地 / 云端 / ZIP 会共用同一个路径，互相覆盖。
            same_author = author_key_of(author) == author_key_of(book_author)
            tag = "" if author and not same_author else f"第{index}版"
            try:
                result = self.ctx.library.split_version_into_book(
                    book.get("book_id") or "", item["file_id"],
                    title, author, completion,
                    safety=self.ctx.safety, library_root=self.ctx.config.dir("library"),
                    confirm_two_books=bool(tag), distinguish_tag=tag,
                    archive_service=self.ctx.archive,
                )
                done.append(f"《{result.get('title') or title}》"
                            + (f"（作者 {author}）" if author else "（作者未知）"))
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{item.get('current_name') or item.get('original_name') or item.get('file_id')}：{exc}")
        lines = [f"原书《{title}》保留「{keep_name}」。"]
        if done:
            lines.append(f"已拆出 {len(done)} 本：" + "、".join(done[:6])
                         + ("…" if len(done) > 6 else ""))
        if failed:
            lines.append(f"有 {len(failed)} 版没拆成（文件还在原处）：")
            lines.extend("· " + text for text in failed[:5])
        QMessageBox.information(self, "整组拆成独立书", "\n".join(lines))
        self.page.refresh()
        if self.page._mode == "version":
            self.reload()


class ConfirmPage(BasePage):
    """待整理：识别不确定的书在这里过一遍。

    2026-12-04 改版：这页自己吃满高度，外层不再纵向滚动；顶部只留
    「标题+计数」「原因筛选」「列表 / 版本对比 / 刷新 / 更多」；表格内部滚动、
    占满中间；底部只留「逐本确认」「批量确认选中」，低频动作进「更多」。
    """

    _prune_ready = Signal(int)
    _auto_rows_ready = Signal(int, object, object)

    HINT_TEXT = (
        "识别不确定的书留在这里；按原因筛选，版本差异/疑似重复去「版本对比」逐版处理。"
        "双击一行看正文并改信息。"
    )

    def __init__(self, ctx):
        super().__init__(ctx)
        self.root.setContentsMargins(10, 8, 10, 6)
        self.root.setSpacing(6)

        self._mode = "list"
        self._books: list[dict] = []
        self._all_books: list[dict] = []
        self._auto_seq = 0
        self._auto_rows_ready.connect(self._on_auto_rows)
        self._cat_buttons: list[QPushButton] = []
        self._cat_sig: tuple | None = None
        self._active_cat: str | None = None
        self._cat_known: set[str] = set()
        self._active_scan: str | None = None
        self._active_completion: str | None = None

        # 第一行：标题 + 计数，右侧是视图切换 / 刷新 / 更多
        header = QHBoxLayout()
        header.setSpacing(8)
        title = QLabel("待整理")
        title.setObjectName("title")
        title.setToolTip(self.HINT_TEXT)
        header.addWidget(title)
        self.count_label = QLabel("")
        self.count_label.setObjectName("hint")
        self.count_label.setWordWrap(False)
        self.count_label.setMinimumWidth(0)
        self.count_label.setToolTip(self.HINT_TEXT)
        header.addWidget(self.count_label, 1)

        self.list_btn = QPushButton("列表")
        self.list_btn.setCheckable(True)
        self.list_btn.setChecked(True)
        self.list_btn.setToolTip("一本书一行，逐本看、逐本确认")
        self.list_btn.clicked.connect(lambda: self._set_mode("list"))
        header.addWidget(self.list_btn)

        self.version_btn = QPushButton("版本对比")
        self.version_btn.setCheckable(True)
        self.version_btn.setToolTip(
            "把每本书的每个版本摊成一行：大小/字数/章节/末章一眼看清，\n"
            "点「保留」选留哪版，或按字数最多/文件最大/章节最多一键批量定版。\n"
            "括号里：差异 = 版本差异本数，重复 = 疑似重复本数"
        )
        self.version_btn.clicked.connect(lambda: self._set_mode("version"))
        header.addWidget(self.version_btn)

        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.setToolTip("重新读取待整理列表和版本组")
        self.refresh_btn.clicked.connect(lambda: self.refresh(force=True))
        header.addWidget(self.refresh_btn)

        # 低频动作全收进「更多」：底部只留逐本确认和批量确认
        self.more_btn = QPushButton("更多…")
        self.more_menu = QMenu(self.more_btn)
        self.more_menu.aboutToShow.connect(self._fill_more_menu)
        self._list_actions = []
        self.more_btn.setMenu(self.more_menu)
        header.addWidget(self.more_btn)
        self.root.addLayout(header)

        # 第二行：原因筛选 chips，数量变了才重建
        reason_row = QHBoxLayout()
        reason_row.setSpacing(6)
        bar_label = QLabel("原因")
        bar_label.setObjectName("hint")
        bar_label.setToolTip(
            "同一个原因点第二次 = 取消筛选，回到全部。\n一本书可能同时有多个原因，会出现在多个分类里。"
        )
        reason_row.addWidget(bar_label)
        self.chips = QWidget()
        self.chips_layout = QHBoxLayout(self.chips)
        self.chips_layout.setContentsMargins(0, 0, 0, 0)
        self.chips_layout.setSpacing(6)
        reason_row.addWidget(self.chips, 1)
        self.scan_filter = QComboBox()
        self.scan_filter.setToolTip("只看扫尾判完结送进来的某一档：疑似完结 / 残缺 / 截断")
        self.scan_filter.addItem("全部扫尾", "")
        self.scan_filter.addItem(SCAN_MAYBE, SCAN_MAYBE)
        self.scan_filter.addItem(SCAN_BROKEN, SCAN_BROKEN)
        self.scan_filter.addItem(SCAN_CUT, SCAN_CUT)
        self.scan_filter.currentIndexChanged.connect(self._set_scan_filter)
        reason_row.addWidget(self.scan_filter)
        self.completion_filter = QComboBox()
        self.completion_filter.setToolTip("只看某一种完结状态：已完结 / 未完结 / 未知")
        self.completion_filter.addItem("全部状态", "")
        self.completion_filter.addItem(Completion.FINISHED, Completion.FINISHED)
        self.completion_filter.addItem(Completion.UNFINISHED, Completion.UNFINISHED)
        self.completion_filter.addItem(Completion.UNKNOWN, Completion.UNKNOWN)
        self.completion_filter.currentIndexChanged.connect(self._set_completion_filter)
        reason_row.addWidget(self.completion_filter)
        self.root.addLayout(reason_row)

        # 第三行：表格 / 版本面板，吃满剩下的全部高度（内部滚动）
        self.table = make_table(
            ["书名", "作者", "完结", "格式", "原文件", "命中信号", "待确认原因"],
            # 七列加起来 675，剩下的宽度全给「待确认原因」；别再让表格出横向滚动条
            [140, 75, 60, 50, 170, 180, 220],
        )
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setMinimumHeight(200)
        self.table.doubleClicked.connect(self._confirm_selected)

        self.version_panel = VersionComparePanel(self)
        self.stack = QStackedWidget()
        list_holder = QWidget()
        list_layout = QVBoxLayout(list_holder)
        list_layout.setContentsMargins(0, 0, 0, 0)
        list_layout.addWidget(self.table)
        self.stack.addWidget(list_holder)          # 0 = 列表
        self.stack.addWidget(self.version_panel)   # 1 = 版本对比
        # 外层不再滚动：栈的最小宽度必须交给窗口决定，否则版本对比那张 11 列的表
        # 会把它撑到 1200+，切回列表时右上角「更多」和表格右边就被挤出窗口。
        self.stack.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.version_panel.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.root.addWidget(self.stack, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        btn = QPushButton("逐本确认")
        btn.setObjectName("primary")
        btn.setToolTip("先看原文档开头，再改书名/作者；双击表格一行也是这个操作")
        btn.clicked.connect(self._confirm_selected)
        buttons.addWidget(btn)
        bulk_btn = QPushButton("批量确认选中")
        bulk_btn.setToolTip("把表格里选中的行（没选行就用「批量」列勾选的组）按现状确认入库")
        bulk_btn.clicked.connect(lambda: self._confirm_bulk(self._selected_rows()))
        buttons.addWidget(bulk_btn)
        # 两个按钮分工不一样，页签切过去就把话写在按钮旁边，省得再猜。
        self.bar_hint = QLabel()
        self.bar_hint.setObjectName("hint")
        self.bar_hint.setWordWrap(False)
        buttons.addWidget(self.bar_hint)
        buttons.addStretch(1)
        self.root.addLayout(buttons)
        self._update_bar_hint()

    def on_shown(self) -> None:
        """从别的页切进来：立刻取一次，别让用户先看 2 秒空表。"""
        if not self.table.rowCount():
            self.count_label.setText("正在读取待整理…")
        self._last_auto_refresh = 0.0
        self.refresh_auto(force=True)

    def refresh_auto(self, force: bool = False) -> None:
        """主窗口每 2 秒的自动刷新：待整理大表没必要跟着任务进度每 2 秒重填。

        30 秒一次也不在界面线程里查库：后台任务正写库时，一次读可能从 0.1 秒
        抖到 2 秒，用户正选着行就被卡住。这里改成后台读取、读完再回主线程贴表。
        """
        # 页面不在前台时不刷：切回来时 on_shown 会强制刷一次。
        if not force and not self.isVisible():
            return
        if not force and time.monotonic() - getattr(self, "_last_auto_refresh", 0.0) < 30.0:
            return
        self._last_auto_refresh = time.monotonic()
        self._auto_seq += 1
        seq = self._auto_seq

        def work() -> None:
            try:
                books = self.ctx.library.pending_books()
                active = self.ctx.version_update.active_book_ids()
            except Exception:  # noqa: BLE001 - 自动刷新失败就等下一轮
                return
            self._auto_rows_ready.emit(seq, books, active)

        threading.Thread(target=work, name="confirm-auto-refresh", daemon=True).start()

    def _on_auto_rows(self, seq: int, books: object, active_ids: object) -> None:
        if seq != self._auto_seq or self._mode != "list":
            return
        started = time.perf_counter()
        self._apply_books(list(books or []), set(active_ids or ()))
        cost = (time.perf_counter() - started) * 1000
        if cost > 150:
            try:
                from ..core.logs import get_logger
                get_logger().warning(f"待整理页贴表偏慢：{cost:.0f} ms（后台已读完，仅界面填充）")
            except Exception:  # noqa: BLE001
                pass

    def refresh(self, force: bool = False) -> None:
        started = time.perf_counter()
        # 手动刷新/切页刷新优先：让还在路上的自动刷新结果作废，免得旧数据盖新数据
        self._auto_seq += 1
        if force:
            self._rows_sig = None
        try:
            self._refresh_rows()
        finally:
            cost = (time.perf_counter() - started) * 1000
            # 超过 150 ms 记一条，下一次卡的时候能直接看出是这页
            if cost > 150 and time.monotonic() - getattr(self, "_slow_log_ts", 0.0) > 30:
                self._slow_log_ts = time.monotonic()
                try:
                    from ..core.logs import get_logger
                    get_logger().warning(
                        f"待整理页刷新偏慢：{cost:.0f} ms（{len(self._books)} 行 / 共 {len(self._all_books)} 本待确认）"
                    )
                except Exception:  # noqa: BLE001
                    pass

    def _auto_prune_stale_versions(self) -> None:
        """每次打开程序静默清一次「写着版本差异、实际只剩一版」的书。

        定版/版本更新会把旧版删掉，这类书没有第二版可比，原因已经失效；
        以前要手点「清掉失效的版本差异」，不点就一直卡在待整理里，
        还让「版本差异 53 本」和对比表「47 组」永远对不上。
        只清这一条原因、把书放行入库，不动任何文件。
        """
        if getattr(self, "_stale_pruned", False):
            return
        self._stale_pruned = True
        self._prune_ready.connect(self._on_prune_ready)

        def work() -> None:
            try:
                result = self.ctx.prune_stale_version_books()
                cleared = int(result.get("cleared") or 0)
            except Exception:  # noqa: BLE001 - 清理失败不该影响页面
                cleared = 0
            self._prune_ready.emit(cleared)

        # 以前这一步在界面线程里跑，300 本要 0.34–0.7 秒，打开待整理先顿一下。
        # 现在放到后台，并且等首屏画完 1.2 秒再动手：立刻跑会和首刷抢 SQLite 写锁，
        # 反而把首刷从 0.3 秒拖到 1.8 秒。
        QTimer.singleShot(1200, lambda: threading.Thread(
            target=work, name="prune-stale-versions", daemon=True).start())

    def _on_prune_ready(self, cleared: int) -> None:
        if not cleared:
            return
        self._auto_note = f"已自动清掉 {cleared} 本失效的版本差异（只剩一版，文件没动）"
        self._rows_sig = None
        self.refresh()

    def _refresh_rows(self) -> None:
        self._auto_prune_stale_versions()
        active_ids = self.ctx.version_update.active_book_ids()
        self._apply_books(self.ctx.library.pending_books(), set(active_ids))

    def _apply_books(self, raw_books: list[dict], active_ids: set[str]) -> None:
        """拿到数据后只做界面这一半：过滤、计数、贴表。后台线程读库时也走这里。"""
        books = [b for b in raw_books if b.get("book_id") not in active_ids]
        self._all_books = books
        counts = summarize([b.get("confirm_reason", "") for b in books])
        shown = [
            b for b in books
            if (self._active_cat is None or self._active_cat in categories_of(b.get("confirm_reason", "")))
            and (self._active_scan is None or scan_kind(b.get("confirm_reason", "")) == self._active_scan)
            and (self._active_completion is None or (b.get("completion") or "未知") == self._active_completion)
        ]
        # 自动刷新（30 秒）会走到这里，别把用户正选着的行弄丢：
        # 先记下选中的 book_id，重填完再按 book_id 选回去。
        keep_selected = {self._books[i]["book_id"] for i in self._selected_rows()}
        self._books = shown
        # 内容没变就别整表重填（几百本时每次重填会有明显的一顿）
        sig = (
            len(shown),
            self._active_cat,
            self._active_scan,
            self._active_completion,
            tuple(b["book_id"] for b in shown[:3]),
            shown[0]["book_id"] if shown else "",
            shown[-1]["book_id"] if shown else "",
            hash(tuple((b["book_id"], b["title"], b["author"], b["completion"],
                        b["formats"], b.get("original") or "", b.get("confirm_reason") or "")
                       for b in shown)) if len(shown) <= 400 else 0,
            max((b.get("updated_at") or "" for b in shown), default=""),
        )
        if sig != getattr(self, "_rows_sig", None):
            self._rows_sig = sig
            self.table.setUpdatesEnabled(False)
            try:
                before = self.table.rowCount()
                self.table.setRowCount(len(shown))
                if before != len(shown):
                    # 行数变了就回到顶部，否则沿用旧滚动位置会截掉第一行
                    self.table.scrollToTop()
                for index, book in enumerate(shown):
                    reason_text = book.get("confirm_reason", "") or ""
                    fill_row(self.table, index, [
                        book["title"], book["author"] or "（未知）", book["completion"] or "未知", book["formats"],
                        book.get("original") or book.get("files") or "（无本地文件）",
                        book.get("tail_signal") or "",
                        reason_text or short_note(reason_text),
                    ], payload=book["book_id"])
                if keep_selected:
                    selection = self.table.selectionModel()
                    selection.clearSelection()
                    for index, book in enumerate(shown):
                        if book["book_id"] in keep_selected:
                            selection.select(
                                self.table.model().index(index, 0),
                                QItemSelectionModel.Select | QItemSelectionModel.Rows,
                            )
            finally:
                self.table.setUpdatesEnabled(True)
        self._paint_counts(counts)

    def _paint_counts(self, counts: dict[str, int] | None = None) -> None:
        """右上角计数、版本按钮、原因 chips 的数字都从这里出，避免各改各的对不上。"""
        if counts is None:
            counts = summarize([b.get("confirm_reason", "") for b in self._all_books])
        for name in ORDER:
            if counts.get(name) or self._active_cat == name:
                self._cat_known.add(name)
        self._rebuild_categories(len(self._all_books), counts)
        version_n = counts.get("版本差异", 0)
        same_n = counts.get("疑似重复", 0)
        self.version_btn.setText(f"版本对比 差{version_n}/重{same_n}")
        # 计数只写本数，完整原因分布进 tooltip，避免把右上角一排按钮挤出窗口
        breakdown = "、".join(f"{name} {counts[name]}" for name in ORDER if counts.get(name))
        if self._active_cat:
            self.count_label.setText(f"{self._active_cat} {len(self._books)} 本 / 共 {len(self._all_books)} 本")
        else:
            self.count_label.setText(f"待确认 {len(self._all_books)} 本")
        note = getattr(self, "_auto_note", "")
        if note:
            self.count_label.setText(self.count_label.text() + f" ｜ {note}")
            self._auto_note = ""
        self.count_label.setToolTip(
            self.HINT_TEXT + (f"\n\n当前原因分布：{breakdown}" if breakdown else "")
        )

    def _rebuild_categories(self, total: int, counts: dict[str, int]) -> None:
        """分类 chips 只在数量/当前筛选变化时重建，避免每次刷新都闪一下。"""
        sig = (total, tuple(counts.get(n, 0) for n in ORDER), self._active_cat)
        if sig == self._cat_sig:
            return
        self._cat_sig = sig
        # 连弹簧一起清掉，否则每次重建都会多留一个 spacer，chips 越推越左
        while self.chips_layout.count():
            item = self.chips_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._cat_buttons = []

        def add(name: str, text: str) -> None:
            button = QPushButton(text)
            button.setCheckable(True)
            button.setChecked((self._active_cat or "") == name)
            button.setCursor(Qt.PointingHandCursor)
            button.setProperty("cat", "true")
            button.setToolTip(
                CATEGORY_HINTS.get(name, "一本书可能同时有多个原因，会出现在多个分类里")
            )
            button.clicked.connect(lambda _checked=False, key=name: self._set_category(key))
            self.chips_layout.addWidget(button)
            self._cat_buttons.append(button)

        add("", f"全部 {total}")
        for name in ORDER:
            if counts.get(name) or name in self._cat_known or self._active_cat == name:
                add(name, f"{name} {counts.get(name, 0)}")
        self.chips_layout.addStretch(1)

    def _set_category(self, name: str) -> None:
        # 再点一次当前分类就取消，回到全部
        self._active_cat = None if (name == "" or name == self._active_cat) else name
        self._cat_sig = None
        self.refresh()
        # 版本对比模式下，原因 chips 也要立刻重筛表格；否则计数变了、表还是 638 组。
        if getattr(self, "_mode", "list") == "version":
            self.version_panel._render()
            self.version_panel._update_summary()

    def _set_scan_filter(self) -> None:
        self._active_scan = self.scan_filter.currentData() or None
        self.refresh()

    def _set_completion_filter(self) -> None:
        self._active_completion = self.completion_filter.currentData() or None
        self.refresh()

    def _confirm_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._books):
            # 只在「批量」列勾了、表格没高亮时，退到第一个勾选的组，别点了没反应
            checked = self._bulk_check_rows()
            if not checked:
                QMessageBox.information(
                    self, "逐本确认",
                    "先点一下表格里要确认的那一行（或在「批量」列勾一本），再看原文档改书名。",
                )
                return
            row = checked[0]
        if row < 0 or row >= len(self._books):
            return
        book_id = self._books[row]["book_id"]
        detail = self.ctx.library.book_detail(book_id)
        if detail is None:
            return
        dialog = ConfirmBookDialog(detail, self.ctx, self)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        if not values["title"]:
            QMessageBox.warning(self, "书名不能为空", "请填写书名后再确认。")
            return
        self._apply_confirm(book_id, values)
        self.refresh()

    def _selected_rows(self) -> list[int]:
        return sorted({index.row() for index in self.table.selectedIndexes() if index.row() < len(self._books)})

    def _delete_rows(self) -> None:
        rows = self._selected_rows()
        if not rows:
            QMessageBox.information(self, "删除", "请先在列表里选中要删除的书（Ctrl/Shift 可多选）。")
            return
        titles = [self._books[row]["title"] for row in rows]
        if QMessageBox.question(
            self, "移入回收站",
            f"把这 {len(rows)} 本移入回收站？\n" + "\n".join("· " + t for t in titles[:6])
            + ("\n…" if len(titles) > 6 else "")
            + "\n\n文件挪进 Library\\_回收站\\，可在「回收站」页恢复；云端副本会在后台一并收进网盘回收站。",
        ) != QMessageBox.Yes:
            return
        removed = 0
        removed_ids: set[str] = set()
        for row in rows:
            book_id = self._books[row]["book_id"]
            try:
                self.ctx.library.trash_book(book_id, self.ctx.safety, self.ctx.library_root,
                                            reason="待确认时被移入回收站")
                removed += 1
                removed_ids.add(book_id)
                self.ctx._resume_confirm_tasks(book_id)   # 移走后任务不再等这本
            except Exception:  # noqa: BLE001
                continue
        _launch_trash_cloud_recycle(self, list(removed_ids))
        QMessageBox.information(self, "已移入回收站", f"已移入回收站 {removed} 本，可在「回收站」页恢复。云端副本正在后台收进网盘回收站。")
        if removed_ids:
            # 不再整页重查 900 本；直接把刚移走的行从当前表格摘掉，点击立刻有反馈。
            for row in sorted(rows, reverse=True):
                if self._books[row]["book_id"] in removed_ids:
                    self.table.removeRow(row)
                    del self._books[row]
            self._all_books = [b for b in self._all_books
                               if b.get("book_id") not in removed_ids]
            # 计数/chips/「版本对比 差x/重y」一起重画，别只改一行字导致三处对不上
            self._rows_sig = None
            self._paint_counts(summarize([b.get("confirm_reason", "")
                                          for b in self._all_books]))

    def _return_to_library(self) -> None:
        rows = self._selected_rows()
        if not rows:
            rows = list(range(len(self._books)))
        if not rows:
            QMessageBox.information(self, "退回书库", "当前没有可退回的书。")
            return
        book_ids = [self._books[r]["book_id"] for r in rows]
        titles = [self._books[r]["title"] for r in rows]
        if QMessageBox.question(
            self, "退回书库",
            f"把这 {len(rows)} 本退回书库（取消待确认）？\n" + "\n".join("· " + t for t in titles[:6])
            + ("\n…" if len(titles) > 6 else "")
            + "\n\n清掉待确认原因和命中信号，文件不动；回到书库后可重新扫尾判定。",
        ) != QMessageBox.Yes:
            return
        result = self.ctx.library.return_to_library(book_ids)
        self.refresh(force=True)
        QMessageBox.information(
            self, "已退回书库",
            f"已退回 {len(result['released'])} 本，回到书库列表；文件未移动。",
        )

    def _bulk_check_rows(self) -> list[int]:
        """「批量」列勾了的组，各取组内第一行；勾选和表格选中是两套，这里统一成行号。"""
        rows: list[int] = []
        for group_id in self._checked_books():
            group = self._groups.get(group_id)
            if not group:
                continue
            first = group.get("first_row", -1)
            if 0 <= first < len(self._books):
                rows.append(first)
        return sorted(set(rows))

    def _confirm_bulk(self, rows: list[int], all_books: bool = False) -> None:
        rows = [row for row in rows if 0 <= row < len(self._books)]
        source = "table" if rows else ""
        if not rows:
            # 以前只认表格高亮，用户在「批量」列打了勾却提示“没选中”，是这里的问题。
            rows = self._bulk_check_rows()
            source = "checked" if rows else ""
        if not rows:
            QMessageBox.information(
                self, "批量确认",
                "还没选书。两种选法都行：\n"
                "· 在表格里点行、Ctrl/Shift 多选；\n"
                "· 或在「批量」列打勾（上面有「全选」）。",
            )
            return
        seen: set[str] = set()
        unique_rows: list[int] = []
        for row in rows:
            book_id = self._books[row]["book_id"]
            if book_id in seen:
                continue
            seen.add(book_id)
            unique_rows.append(row)
        rows = unique_rows
        rest = len(self._books) - len(rows)
        text = (
            f"将按当前提取结果确认 {len(rows)} 本，文件名按规范整理后归档到书库"
            "（本来就在书库里的不会重复移动）。\n"
            "书名/作者/完结状态都不会再改，之后仍可在书库里修正。\n"
            "有版本差异、疑似重复或疑似番外的，只保存书名/作者，仍留在待确认，"
            "要去「版本对比」处理完才能入库。"
        )
        will_defer = [
            row for row in rows
            if any(word in (self._books[row].get("confirm_reason") or "")
                   for word in ("版本", "重复", "番外"))
        ]
        if will_defer and len(will_defer) == len(rows):
            # 版本对比页里这些都是版本差异类，按现状确认入库对它们没用，直接指到定版那条路。
            QMessageBox.information(
                self, "这些要先定版",
                f"选中的 {len(rows)} 本全是版本差异/重复类，先确认入库没用——"
                "只会存下书名和作者，书还留在待确认。\n\n"
                "要处理它们：在「批量」列勾好这几组，把「保留」列点到要留的那一版，"
                "再点上面的「应用保留项」。",
            )
            return
        if will_defer:
            text += (f"\n\n选中的里面有 {len(will_defer)} 本带版本/重复遗留问题："
                     "这次只保存书名和作者，仍留在待确认，得去「版本对比」定版才算入库。")
        if source == "checked":
            text = f"范围是「批量」列勾选的 {len(rows)} 组（没在表格里选行）。\n" + text
        if all_books:
            text = (
                f"你点的是「全部确认」，会确认当前分类下全部 {len(rows)} 本，"
                "不是只确认你选中的那几本。\n\n" + text
            )
        if rest:
            text += f"\n其余 {rest} 本保持不动。"
        if all_books:
            reply = QMessageBox.warning(
                self, "确认全部？", text, QMessageBox.Yes | QMessageBox.No, QMessageBox.No
            )
        else:
            reply = QMessageBox.question(self, "批量确认", text)
        if reply != QMessageBox.Yes:
            return
        items = []
        for row in rows:
            book = self._books[row]
            items.append((book["book_id"], {
                "title": book["title"] or "未识别",
                "author": book.get("author") or "",
                "completion": book.get("completion") or "未知",
            }))
        done, problems, deferred = self._apply_many(items, "批量确认")
        self.refresh()
        if self._bulk_cancelled:
            QMessageBox.information(
                self, "已停止",
                f"已确认入库 {done} 本，剩余 {len(rows) - done} 本仍留在待确认中心。",
            )
            return
        msg = f"已确认入库 {done} 本"
        if deferred:
            msg += (f"；{len(deferred)} 本只保存了书名/作者，"
                    "还有版本冲突/疑似重复没处理，仍在待确认")
        if rest:
            msg += f"；其余 {rest} 本留在待确认中心"
        if problems:
            QMessageBox.warning(
                self, "部分没成功",
                msg + f"；{len(problems)} 本没成功\n\n" + "\n".join(problems[:8]),
            )
        else:
            QMessageBox.information(self, "批量确认完成", msg)

    def _mark_complete(self) -> None:
        """状态冲突这一类最常见的处理：书本身没问题，只是完结状态没判定成「已完结」。

        一键把这批标成「已完结」并确认入库，书名/作者一概不动，省得逐本开窗。
        """
        selected = self._selected_rows()
        rows = selected or list(range(len(self._books)))
        if not rows:
            prompts.notify_skip(self, self.ctx, "改为已完结", "待确认里现在是空的。",
                                "confirm_mark_complete_empty")
            return
        scope = "选中的" if selected else (
            f"「{self._active_cat}」这一类" if self._active_cat else "当前列表里的"
        )
        targets = [r for r in rows if (self._books[r].get("completion") or "") != "已完结"]
        placeholder = [
            r for r in targets
            if not (self._books[r].get("title") or "").strip()
            or (self._books[r].get("title") or "").startswith("未识别")
        ]
        if not targets:
            prompts.notify_skip(self, self.ctx, "改为已完结",
                                f"{scope}这 {len(rows)} 本已经是「已完结」了，没有需要改的。",
                                "confirm_mark_complete_nothing")
            return
        text = (
            f"把{scope} {len(targets)} 本的完结状态改成「已完结」并确认入库？\n"
            "书名/作者保持现在的值，文件按规范名重命名后归档到书库（已在书库的不会重复移动）。"
        )
        if placeholder:
            text += f"\n\n其中 {len(placeholder)} 本连书名都还没认出来，会跳过——那几本得逐本确认。"
        if QMessageBox.question(self, "改为已完结", text) != QMessageBox.Yes:
            return
        items = []
        skipped = []
        for row in targets:
            book = self._books[row]
            title = (book.get("title") or "").strip()
            if not title or title.startswith("未识别"):
                skipped.append(f"{book.get('original') or book.get('files') or book['book_id']}：书名未识别")
                continue
            items.append((book["book_id"], {
                "title": title,
                "author": book.get("author") or "",
                "completion": "已完结",
            }))
        done, problems, deferred = self._apply_many(items, "改为已完结")
        self.refresh()
        if self._bulk_cancelled:
            QMessageBox.information(
                self, "已停止",
                f"已处理 {done} 本，剩余 {len(items) - done} 本仍留在待确认中心。",
            )
            return
        msg = f"已改成「已完结」并确认入库 {done} 本"
        if deferred:
            msg += f"；{len(deferred)} 本只保存了完结状态，版本冲突还没处理，仍在待确认"
        issues = skipped + problems
        if issues:
            QMessageBox.warning(
                self, "部分没处理",
                msg + f"；{len(issues)} 本没动\n\n" + "\n".join(issues[:8]),
            )
        else:
            QMessageBox.information(self, "改为已完结完成", msg)

    def _package_rule_reidentify(self) -> None:
        """给待确认里的书套一条「本包专用正则」重识别；同包的书可以一起处理。"""
        rows = self._selected_rows()
        if not rows:
            QMessageBox.information(
                self, "本包正则重识别",
                "先在列表里选中一本书（Ctrl/Shift 可多选）。如果这本书来自某个压缩包，"
                "下面会自动带出同一个包里还在待确认的其他书。",
            )
            return
        picked = [self._books[row] for row in rows if 0 <= row < len(self._books)]
        refs = {b.get("source_ref") or "" for b in picked if b.get("source_ref")}
        scope = picked
        package_name = ""
        if len(refs) == 1:
            ref = next(iter(refs))
            package_name = Path(ref).name
            same = [b for b in self._all_books if (b.get("source_ref") or "") == ref]
            if len(same) > len(picked):
                answer = QMessageBox.question(
                    self, "同一个包",
                    f"检测到同一个压缩包里还有 {len(same)} 本在待确认（你只选了 {len(picked)} 本）。\n\n"
                    f"要把「{package_name}」里的这些书一起重识别吗？\n"
                    "选「Yes」= 整包一起，选「No」= 只处理选中的。",
                    QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                )
                if answer == QMessageBox.Cancel:
                    return
                if answer == QMessageBox.Yes:
                    scope = same
        samples: list[str] = []
        for book in scope:
            for name in (book.get("original_names") or []):
                if name and name not in samples:
                    samples.append(name)
        dialog = NameRuleDialog(
            self.ctx, samples,
            heading=f"本包正则重识别 · {package_name or '选中的书'}（{len(scope)} 本）",
            scope_note=(
                "这条正则只用于这次重识别，不写进全局规则库。"
                "先用样本文件名测试，确认能取到书名/作者；下一步会列出每本「旧 → 新」让你勾。"
            ),
            accept_text="预览重识别结果",
        )
        if dialog.exec() != QDialog.Accepted:
            return
        rule = dialog.values()
        previews = []
        errors = []
        for book in scope:
            try:
                row = self.ctx.library.reidentify(book["book_id"], name_rule=rule)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{book.get('title') or book['book_id']}：{exc}")
                continue
            if row and row.get("changed"):
                previews.append(row)
        if not previews:
            text = f"这 {len(scope)} 本用这条正则没有识别出新书名/作者。"
            if errors:
                text += "\n出错：" + "；".join(errors[:4])
            QMessageBox.information(self, "没有变化", text)
            return
        preview = ReidentifyDialog(previews, self)
        if preview.exec() != QDialog.Accepted:
            return
        targets = preview.selected_values()
        done, renamed, failed = 0, 0, list(errors)
        for target in targets:
            try:
                self.ctx.library.reidentify(
                    target["book_id"], apply=True,
                    title_override=target["title"],
                    author_override=target["author"],
                    name_rule=rule,
                )
                done += 1
                if preview.rename_local.isChecked():
                    renamed += len(self.ctx.library.rename_current_files(
                        target["book_id"], self.ctx.safety))
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{target.get('title') or target['book_id']}：{exc}")
        text = f"本包正则已修正 {done} 本。"
        if preview.rename_local.isChecked():
            text += f"本地文件改名 {renamed} 个。"
        if failed:
            text += f"\n未完成 {len(failed)} 个（列前 4 个）：" + "；".join(failed[:4])
        QMessageBox.information(self, "本包正则重识别", text)
        self.refresh()

    def _prune_stale_versions(self) -> None:
        """只剩一个文件的「版本差异」书：没有第二版可比，原因清掉直接入库。"""
        items = self.ctx.library.stale_version_books()
        if not items:
            QMessageBox.information(
                self, "没有可清理的",
                "待确认里没有「写着版本差异、实际只剩一版」的书了。",
            )
            return
        preview = "\n".join("· " + (i["title"] or "未命名") for i in items[:8])
        if QMessageBox.question(
            self, "清掉失效的版本差异",
            f"这 {len(items)} 本原因是版本差异，但实际只剩一个文件，没有第二版可比，"
            "版本对比表也放不进去。\n\n"
            "清掉这条原因后它们会按规范名整理进书库；不删除任何文件，"
            "作者缺失、疑似重复等其他问题照样留着。\n\n"
            + preview + ("\n…" if len(items) > 8 else "") + "\n\n继续？",
        ) != QMessageBox.Yes:
            return
        progress = QProgressDialog("清理失效的版本差异 0", "停止", 0, len(items), self)
        progress.setWindowTitle("清理失效的版本差异")
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        result = {"total": len(items), "cleared": 0, "kept": 0, "problems": []}
        for index, item in enumerate(items, 1):
            progress.setLabelText(f"清理失效的版本差异 {index}/{len(items)}：{item['title'][:24]}")
            progress.setValue(index)
            QApplication.processEvents()
            if progress.wasCanceled():
                break
            try:
                outcome = self.ctx.library.clear_version_reasons(item["book_id"])
                if outcome["cleared"]:
                    self.ctx.library.finalize_files(
                        item["book_id"], self.ctx.safety, self.ctx.config.dir("library")
                    )
                    result["cleared"] += 1
                else:
                    result["kept"] += 1
            except Exception as exc:  # noqa: BLE001
                result["problems"].append(f"{item['title']}：{exc}")
        progress.close()
        self.refresh(force=True)
        msg = f"清掉并入库 {result['cleared']} 本"
        if result["kept"]:
            msg += f"；{result['kept']} 本还有别的问题，仍留在待确认"
        if result["problems"]:
            msg += f"；{len(result['problems'])} 本没成功\n\n" + "\n".join(result["problems"][:6])
        QMessageBox.information(self, "清理完成", msg)

    def _reidentify_all(self) -> None:
        """拿登记的原文件名把待确认里每本书重跑一遍，然后用一张表交代：哪几本齐了、哪几本还缺什么。"""
        if not self._books:
            QMessageBox.information(self, "重新识别", "待确认里现在是空的。")
            return
        changed = 0
        for book in self._books:
            try:
                row = self.ctx.library.reidentify(book["book_id"], apply=True)
            except Exception:  # noqa: BLE001
                row = None
            if row and row.get("changed"):
                changed += 1
        pending = self.ctx.library.pending_books()

        rows = []
        for book in pending:
            reason = (book.get("confirm_reason") or "").strip()
            done = bool(book.get("title") and book.get("author") and not reason)
            rows.append({
                "book_id": book["book_id"],
                "ok": done,
                # 待确认里的 title 可能就是「未识别_[更22]《…》」这种原串，照实显示，别藏
                "title": book.get("title") or "",
                "author": book.get("author") or "",
                "completion": book.get("completion") or "未知",
                "file": book.get("files") or "",
                "origin": book.get("original") or book.get("files") or "",
                "reason": "" if done else (reason or "识别有疑问"),
            })

        note = (f"拿每本书登记的原文件名重跑了一遍规则：改写了 {changed} 本的书名或作者。"
                f"下表里「直接入库」那几本现在书名和作者都齐、没有遗留问题。")
        dialog = ImportConfirmDialog(
            rows, note, self, heading="重新识别完成 · 逐本看结果"
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            self.refresh()
            return
        picked = dialog.confirmed_rows()
        items = [(item["book_id"], {"title": item["title"], "author": item["author"],
                                    "completion": item["completion"]}) for item in picked]
        done, problems, deferred = self._apply_many(items, "重新识别后入库")
        left = len(rows) - done
        self.refresh()
        text = f"已确认入库 {done} 本"
        if deferred:
            text += f"；{len(deferred)} 本只保存了书名/作者，仍有版本或重复问题待处理"
        if left > 0:
            text += f"；{left} 本留在待确认中心（可按原因分类再看）"
        if problems:
            QMessageBox.warning(
                self, "部分没成功",
                text + f"；{len(problems)} 本没成功\n\n" + "\n".join(problems[:8]),
            )
        else:
            QMessageBox.information(self, "重新识别完成", text)

    def _apply_many(self, items: list[tuple[str, dict]], summary: str) -> tuple[int, list[str], list[str]]:
        """逐本确认入库，带进度条；最后统一写一条审计、统一唤醒任务。

        只有书名/作者/完结都确认完、且没有版本差异等遗留问题的书才算“入库”；
        还有版本冲突的书只保存字段，继续留在待确认中心。
        几百本逐本开事务会把主线程占住十几秒，Windows 直接标「未响应」，
        所以每本结束后让一次事件循环，进度条本身也是模态的（2 秒刷新会自己跳过）。
        """
        total = len(items)
        self._bulk_cancelled = False
        progress = QProgressDialog(f"{summary} 0/{total} …", "停止", 0, total, self)
        progress.setWindowTitle(summary)
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setCancelButtonText("停止")
        progress.canceled.connect(lambda: setattr(self, "_bulk_cancelled", True))
        progress.show()

        done, problems, confirmed = 0, [], []
        deferred: list[str] = []
        for index, (book_id, values) in enumerate(items, 1):
            if self._bulk_cancelled:
                break
            title = values.get("title") or book_id
            try:
                self.ctx.confirm_book(book_id, title, values.get("author") or "",
                                      values.get("completion") or "未知")
                if self.ctx.library.is_needs_confirm(book_id):
                    detail = self.ctx.library.book_detail(book_id) or {}
                    deferred.append(
                        f"{title}：{short_note(detail.get('confirm_reason') or '')}"
                    )
                else:
                    confirmed.append(book_id)
                    done += 1
            except Exception as exc:  # noqa: BLE001
                problems.append(f"{title}：{exc}")
            progress.setLabelText(f"{summary} {index}/{total}：{title[:26]}")
            progress.setValue(index)
            QApplication.processEvents()
            if self._bulk_cancelled:
                break
        try:
            progress.canceled.disconnect()
        except (RuntimeError, TypeError):
            pass
        progress.close()

        if confirmed:
            audit(self.ctx.db, "library", "confirm_bulk",
                  f"{summary}：{len(confirmed)} 本按当前识别结果入库"
                  + (f"，{len(deferred)} 本只保存字段、仍待处理版本/重复问题" if deferred else ""))
            self.ctx._resume_confirm_tasks_bulk(confirmed)
        return done, problems, deferred

    def _fill_more_menu(self) -> None:
        """「更多」按当前页签现装菜单。

        以前是建一次菜单、切页签时把整组动作 disable。菜单项在 QMenu 里颜色是统一的，
        禁用后看着照样能点，点了却没反应，等于骗人。列表页的动作全靠表格选中行，
        版本对比页根本用不上，就干脆不往里放。
        """
        menu = self.more_menu
        menu.clear()
        if self._mode == "list":
            menu.addAction("改为「已完结」", self._mark_complete)
            menu.addAction("扫结尾判完结…", self._scan_completion_by_tail)
            menu.addAction(
                "全部确认（当前筛选）",
                lambda: self._confirm_bulk(list(range(len(self._books))), all_books=True),
            )
            menu.addSeparator()
            menu.addAction("清掉失效的版本差异（只剩一版）", self._prune_stale_versions)
            menu.addSeparator()
            menu.addAction("重新识别全部", self._reidentify_all)
            menu.addAction("本包正则重识别", self._package_rule_reidentify)
            menu.addSeparator()
            menu.addAction("退回书库（取消待确认）", self._return_to_library)
            menu.addAction("移入回收站", self._delete_rows)
        else:
            menu.addAction("扫结尾判完结…", self._scan_completion_by_tail)
            menu.addSeparator()
            menu.addAction("清掉失效的版本差异（只剩一版）", self._prune_stale_versions)
            menu.addSeparator()
            menu.addAction("重新载入版本对比", self.version_panel.reload)
            menu.addAction("重新识别全部", self._reidentify_all)
            menu.addAction("本包正则重识别", self._package_rule_reidentify)
        self._list_actions = menu.actions()

    def _scan_completion_by_tail(self) -> None:
        """扫结尾判完结，只扫这页涉及的书（列表页=当前列表，版本页=对比里的书）。"""
        from .dialogs import CompletionScanDialog

        if self._mode == "list":
            ids = [row["book_id"] for row in self._books]
        else:
            ids = [group["book"]["book_id"]
                   for group in self.version_panel._groups.values() if group.get("book")]
        dialog = CompletionScanDialog(self.ctx, self, book_ids=ids or None)
        if dialog.exec():
            if self._mode == "list":
                self.refresh(force=True)
            else:
                self.version_panel.reload()

    def _set_mode(self, mode: str) -> None:
        is_list = mode == "list"
        self._mode = mode
        self.stack.setCurrentIndex(0 if is_list else 1)
        self.list_btn.setChecked(is_list)
        self.version_btn.setChecked(not is_list)
        if not is_list:
            # reload 现在只启动后台查询，马上返回；不要在这里包 WaitCursor，
            # 否则光标一闪就恢复，用户反而不知道表还在填充。
            self.version_panel.reload()
        else:
            # 不再强制重查：刷新有「数据库指纹 + 行内容」判断，数据没变时几乎零成本，
            # 从版本对比切回来不会再白等一百多毫秒。
            self.refresh()
        self._update_bar_hint()

    def _update_bar_hint(self) -> None:
        label = getattr(self, "bar_hint", None)
        if label is None:
            return
        if self._mode == "version":
            label.setText(
                "版本差异：勾「批量」定「保留」→「应用保留项」；疑似重复：默认每本候选勾一版，可多勾几本，没勾的进回收站"
            )
        else:
            label.setText("勾选状态和表格选中都认：选行就处理选中行，没选行就用「批量」列勾的组")

    def _apply_picks(self, picks: list[dict], summary: str, *, skip_cloud: bool = False) -> None:
        """按版本对比结果逐组定版：版本差异留一版、疑似重复留一本，其余进回收站。"""
        total = len(picks)
        if not total:
            return
        progress = QProgressDialog(f"{summary} 0/{total} …", "", 0, total, self)
        progress.setWindowTitle(summary)
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setCancelButton(None)
        progress.show()

        done, problems, confirmed, submitted = 0, [], [], 0
        released: list[str] = []
        bulk_picks: list[dict] = []
        cross_groups = 0
        for index, pick in enumerate(picks, 1):
            progress.setLabelText(f"{summary} {index}/{total}")
            book_id = pick["book_id"]
            keep_id = pick["file_id"]
            try:
                if pick.get("kind") == "duplicates":
                    keeps = list(pick.get("keeps") or [])
                    if not keeps:
                        keeps = [{"book_id": book_id, "file_id": keep_id}]
                    cross_ids = set(pick.get("cross") or [])
                    if cross_ids:
                        # 组里只剩待整理这一本、同名对手都在书库：只放行勾中的待整理这本，
                        # 书库的书一本都不动。以前这里一刀切拒绝，点「应用保留项」永远没反应。
                        own = [k for k in keeps if k.get("book_id") not in cross_ids]
                        if not own:
                            problems.append(
                                f"《{pick.get('title') or pick.get('group_id') or ''}》："
                                f"勾中的是书库里的书（{len(cross_ids)} 本），这里不能动它，"
                                "请去书库单本处理"
                            )
                            progress.setValue(index)
                            QApplication.processEvents()
                            continue
                        keeps = own
                        cross_groups += 1
                    keep_ids = {item["book_id"] for item in keeps}
                    others = [
                        bid for bid in pick.get("book_ids") or []
                        if bid not in keep_ids and bid not in cross_ids
                    ]
                    released.extend(others)
                    result = self.ctx.library.apply_duplicate_choices(
                        keeps, others, self.ctx.safety, self.ctx.library_root,
                    )
                    problems.extend(result.get("failed") or [])
                    for item in keeps:
                        if not result.get("needs_confirm", {}).get(item["book_id"], True):
                            self.ctx.library.finalize_files(
                                item["book_id"], self.ctx.safety, self.ctx.library_root,
                            )
                            confirmed.append(item["book_id"])
                else:
                    completion = pick.get("book_completion") or ""
                    reason = pick.get("confirm_reason") or ""
                    if not pick.get("keep_is_current") and "→" in reason:
                        head = reason.split("→", 1)[1].split("·", 1)[0].strip()
                        if head in ("已完结", "未完结", "完结未知", "未知"):
                            completion = head
                    # 版本类的先攒起来，最后一次性提交：归档按包合并重写，不再一本复制一次整包
                    bulk_picks.append({
                        "book_id": book_id,
                        "keep_file_id": keep_id,
                        "completion": completion,
                    })
                done += 1
            except Exception as exc:  # noqa: BLE001
                problems.append(f"{book_id}：{exc}")
            progress.setValue(index)
            QApplication.processEvents()
        progress.close()

        if len(bulk_picks) == 1:
            pick = bulk_picks[0]
            try:
                self.ctx.version_update.enqueue_keep(
                    pick["book_id"], pick["keep_file_id"],
                    completion=pick["completion"], skip_cloud=skip_cloud)
                submitted = 1
            except Exception as exc:  # noqa: BLE001
                problems.append(f"{pick['book_id']}：{exc}")
        elif bulk_picks:
            try:
                report = self.ctx.version_update.enqueue_keep_bulk(
                    bulk_picks, skip_cloud=skip_cloud)
                submitted = int(report.get("accepted") or 0)
                for item in (report.get("skipped") or [])[:20]:
                    problems.append(f"跳过：{item}")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"批量提交失败：{exc}")

        audit(self.ctx.db, "library", "version_batch",
              f"{summary}：{done}/{total} 组已提交版本更新/定版")
        if confirmed or released:
            self.ctx._resume_confirm_tasks_bulk(confirmed + released)

        if submitted:
            if skip_cloud:
                note = (f"已提交 {submitted} 个「仅本地」版本更新任务：只归位本地文件、替换 ZIP、"
                        "更新数据库，不上传云端，不耗流量。\n"
                        "提交后这些书会立刻从待整理隐藏；任务成功后正式定版并标成「待上传」，"
                        "如果失败会重新回到待整理。")
            else:
                note = (f"已提交 {submitted} 个版本更新任务：云端、ZIP、数据库和旧版删除都由后台任务完成。\n"
                        "提交后这些书会立刻从待整理隐藏；任务成功后正式定版，失败会重新回来。")
            note += ("\n后台会先判「同一版」：章节数一致、正文重合 ≥0.97、字节差 ≤15% 的"
                     "（只多了广告/插图/站点尾巴）直接跳过，不上传也不改文件。")
            if confirmed:
                note += f"\n另有 {len(confirmed)} 本疑似重复已直接定版。"
        else:
            note = (f"处理 {done}/{total} 组：{len(confirmed)} 本原因已清空、按规范名归档入库；"
                    f"其余 {done - len(confirmed)} 本还有别的疑问，仍留在待确认。\n"
                    "放弃的版本/重复书在 Library\\_回收站\\，确认没问题后可在「回收站」彻底删除。")
            if released:
                note += "\n云端副本已同时在网盘里收进 小说书库/_回收站（手机端看不到），恢复时会挪回；归档索引也同步剔掉了。"
        if cross_groups:
            note += (f"\n\n其中 {cross_groups} 组的同名对手在书库：只放行了待整理里的那本，"
                    "书库里同名的书一本都没动。要合并或清理书库那几本，请到书库单本处理。")
        if released:
            # 云端隔离放后台：webdav 一次 MOVE 约 1 秒，几十本不能卡在界面里
            workers = getattr(self, "_trash_cloud_workers", None)
            if workers is None:
                workers = self._trash_cloud_workers = []
            worker = _TrashCloudWorker(self.ctx, released, self)
            worker.finished_with.connect(
                lambda got: self._on_trash_cloud_done(got))
            workers.append(worker)
            worker.start()
        if problems:
            note += "\n\n有几处没做成：\n" + "\n".join(problems[:8])
            if len(problems) > 8:
                note += f"\n…共 {len(problems)} 处"
        QMessageBox.information(self, "版本对比完成", note)
        self.refresh(force=True)
        if self._mode == "version":
            self.version_panel.reload()

    def _on_trash_cloud_done(self, got: dict) -> None:
        moved = len(got.get("moved") or [])
        failed = got.get("failed") or []
        self.ctx.logger.info("回收站云端隔离：收走 %s 个，失败 %s 个", moved, len(failed))
        for item in failed[:5]:
            self.ctx.logger.warning("回收站云端隔离失败：%s", item)

    def _apply_confirm(self, book_id: str, values: dict) -> None:
        changes = self.ctx.confirm_book(book_id, values["title"], values["author"], values["completion"])
        detail = self.ctx.library.book_detail(book_id) or {}
        if self.ctx.library.is_needs_confirm(book_id):
            remaining = short_note(detail.get("confirm_reason") or "")
            audit(self.ctx.db, "library", "confirm_partial",
                  f"人工确认字段 {values['title']} / {values['author']}；"
                  f"仍待处理：{detail.get('confirm_reason') or '未记录'}")
            QMessageBox.information(
                self, "已保存，但还没处理完",
                f"书名/作者/完结状态已经保存，但这本还有遗留问题：\n\n"
                f"{detail.get('confirm_reason') or remaining}\n\n"
                "它仍留在待确认中心。版本冲突或疑似重复请切到「版本对比」"
                "选一版保留；处理好之后才会真正进书库。",
            )
            return
        audit(self.ctx.db, "library", "confirm",
              f"人工确认 {values['title']} / {values['author']}；归档：{changes}")
        self._resume_tasks_for(book_id)

    def _resume_tasks_for(self, book_id: str) -> None:
        self.ctx._resume_confirm_tasks(book_id)


# ================= 回收站 =================
class TrashPage(BasePage):
    def __init__(self, ctx):
        super().__init__(ctx)
        header = QHBoxLayout()
        title = QLabel("回收站")
        title.setObjectName("title")
        header.addWidget(title)
        header.addStretch(1)
        self.root.addLayout(header)

        hint = QLabel(
            "从书库或待确认移进来的书都在这里：本地文件放在 Library\\_回收站\\，随时可以恢复；"
            "云端副本已在网盘回收站隔离，恢复时会挪回。回收站只是暂存，不做归档备份。\n"
            "【彻底删除】= 删本地文件和库记录，默认连云端一并删除；删了就找不回来。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.root.addWidget(hint)

        self.table = make_table(
            ["书名", "作者", "完结", "删除时间", "本地文件", "云端"],
            [250, 130, 70, 150, 110, 60],
        )
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.root.addWidget(self.table)

        buttons = QHBoxLayout()
        restore_btn = QPushButton("恢复选中")
        restore_btn.setObjectName("primary")
        restore_btn.clicked.connect(self._restore)
        buttons.addWidget(restore_btn)
        purge_btn = QPushButton("彻底删除")
        purge_btn.setToolTip("彻底删除本地文件和库记录，默认连云端一并删除；可在弹窗改只删本地")
        purge_btn.clicked.connect(self._purge)
        buttons.addWidget(purge_btn)
        empty_btn = QPushButton("清空回收站")
        empty_btn.clicked.connect(self._purge_all)
        buttons.addWidget(empty_btn)
        refresh_btn = QPushButton("刷新")
        refresh_btn.clicked.connect(self.refresh)
        buttons.addWidget(refresh_btn)
        buttons.addStretch(1)
        self.count_label = QLabel("")
        self.count_label.setObjectName("hint")
        buttons.addWidget(self.count_label)
        self.root.addLayout(buttons)
        self._rows: list[dict] = []

    def refresh_auto(self) -> None:
        """主窗口每 2 秒轮询：回收站不会自己变，别每 2 秒重填 500 多行。"""
        if not self.isVisible():
            return
        if time.monotonic() - getattr(self, "_last_auto_refresh", 0.0) < 15.0:
            return
        self._last_auto_refresh = time.monotonic()
        self.refresh()

    def refresh(self) -> None:
        rows = self.ctx.library.list_trash()
        self._rows = rows
        self.table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            deleted = row["deleted_at"]
            # 兜底：万一哪个查询又回成字符串，也别让整张表填不下去
            if hasattr(deleted, "strftime"):
                stamp = deleted.strftime("%Y-%m-%d %H:%M")
            else:
                stamp = str(deleted)[:16] if deleted else ""
            fill_row(
                self.table, index,
                [row["title"], row["author"] or "（未知）", row["completion"] or "未知",
                 stamp, row["files"], row["cloud"]],
                payload=row["book_id"],
            )
        self.count_label.setText(f"回收站 {len(rows)} 本")

    def _selected(self) -> list[dict]:
        rows = sorted({index.row() for index in self.table.selectedIndexes() if index.row() < len(self._rows)})
        return [self._rows[row] for row in rows]

    def _restore(self) -> None:
        rows = self._selected()
        if not rows:
            QMessageBox.information(self, "恢复", "请先在列表里选中要恢复的书（Ctrl/Shift 可多选）。")
            return
        restored, failed = 0, []
        for row in rows:
            try:
                self.ctx.library.restore_book(row["book_id"], self.ctx.safety, self.ctx.library_root)
                restored += 1
                self.ctx._resume_confirm_tasks(row["book_id"])
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{row['title']}：{exc}")
        text = f"已恢复 {restored} 本，文件回到书库目录。"
        if failed:
            text += "\n失败：" + "；".join(failed[:4])
        QMessageBox.information(self, "恢复完成", text)
        self.refresh()

    def _archive_and_purge(self) -> None:
        rows = self._selected()
        if not rows:
            QMessageBox.information(self, "归档", "请先在列表里选中要归档的书（Ctrl/Shift 可多选）。")
            return
        ok, why = self.ctx.archive.available()
        if not ok:
            QMessageBox.warning(self, "归档不可用", why)
            return
        titles = [row["title"] for row in rows]
        if QMessageBox.question(
            self, "归档并延迟删除",
            f"把这 {len(rows)} 本打包进 Archive 下的 ZIP 字母包，校验通过后登记归档位置？\n"
            + "\n".join("· " + t for t in titles[:6]) + ("\n…" if len(titles) > 6 else "")
            + "\n\n本地副本会保留 3 天，到期自动删除；书库记录和云端副本保留。"
            + "\n任何一步（追加 / 完整性校验）失败，源文件都原地保留，不会删。",
        ) != QMessageBox.Yes:
            return
        ids = [row["book_id"] for row in rows]
        progress = QProgressDialog("准备归档…", "取消", 0, 100, self)
        progress.setWindowTitle("归档")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setValue(0)
        cancelled = {"flag": False}

        def on_progress(value: int, text: str) -> None:
            progress.setValue(min(value, 100))
            progress.setLabelText(text)
            QApplication.processEvents()
            if progress.wasCanceled():
                cancelled["flag"] = True

        try:
            result = self.ctx.archive.archive_books(ids, on_progress)
        except Exception as exc:  # noqa: BLE001
            progress.close()
            QMessageBox.warning(self, "归档失败", f"归档没有开始或中途失败，源文件未删除：{exc}")
            self.refresh()
            return
        progress.close()
        if cancelled["flag"] and not result["archived"]:
            QMessageBox.information(self, "已取消", "归档已取消，源文件没有动。")
            self.refresh()
            return

        failed = list(result["failed"])
        text = (
            f"归档 {len(result['archived'])} 本（包：{'、'.join(result['groups']) or '无'}）。\n"
            f"已登记归档位置；本地副本保留 {self.ctx.archive.retain_days()} 天，到期自动删。"
            "书库记录和云端副本保持不动。"
        )
        if result["skipped"]:
            text += "\n跳过：" + "；".join(result["skipped"][:4])
        if failed:
            text += "\n未完成（源文件保留）：" + "；".join(failed[:4])
        QMessageBox.information(self, "归档完成", text)
        self.refresh()

    def _cloud_purger(self):
        """返回一个「删云端文件」回调：paths -> (已删, 失败说明)。账户连不上就不删。"""

        def _purge(paths):
            ok, bad = [], []
            try:
                account = self.ctx.accounts.primary()
            except Exception as exc:  # noqa: BLE001
                return ok, [f"取云端账户失败：{exc}"]
            if not account:
                return ok, ["没有可用的云端账户，云端文件没删"]
            try:
                client = self.ctx.accounts.client(account["id"])
            except Exception as exc:  # noqa: BLE001
                return ok, [f"连不上云端：{exc}"]
            for p in paths:
                try:
                    if client.exists(p):
                        client.delete(p)
                    ok.append(p)
                except Exception as exc:  # noqa: BLE001
                    bad.append(f"云端 {p.rsplit('/', 1)[-1]}：{exc}")
            return ok, bad

        return _purge

    def _purge(self) -> None:
        rows = self._selected()
        if not rows:
            QMessageBox.information(self, "彻底删除", "请先在列表里选中要彻底删除的书。")
            return
        titles = [row["title"] for row in rows]
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("彻底删除")
        box.setText(
            f"彻底删除这 {len(rows)} 本？\n" + "\n".join("· " + t for t in titles[:6])
            + ("\n…" if len(titles) > 6 else "")
            + "\n\n本地文件和数据库记录会真的删掉，无法恢复；云端文件默认一并删除。"
            "想保留网盘备份可以只删本地。"
        )
        cloud_btn = box.addButton("连云端一起删", QMessageBox.AcceptRole)
        local_btn = box.addButton("只删本地", QMessageBox.DestructiveRole)
        box.addButton("取消", QMessageBox.RejectRole)
        box.setDefaultButton(cloud_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked is cloud_btn:
            with_cloud = True
        elif clicked is local_btn:
            with_cloud = False
        else:
            return
        purger = self._cloud_purger() if with_cloud else None
        if with_cloud:
            try:
                self.ctx.backup_mirror.delete_backup_for_books([row["book_id"] for row in rows])
            except Exception as exc:  # noqa: BLE001
                from ..core.logs import get_logger
                get_logger().warning("备份盘跟随删除失败", exc_info=True)
        purged, failed = 0, []
        files = 0
        cloud = 0
        for row in rows:
            try:
                result = self.ctx.library.purge_book(
                    row["book_id"], self.ctx.safety, self.ctx.library_root,
                    delete_cloud=purger)
                purged += 1
                files += len(result["deleted_files"])
                cloud += len(result["cloud_deleted"])
                failed.extend(result["failed"])
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{row['title']}：{exc}")
        text = f"已彻底删除 {purged} 本，删掉本地文件 {files} 个。"
        if cloud:
            text += f"\n云端文件删掉 {cloud} 个。"
        if failed:
            text += f"\n未完成 {len(failed)} 个（列前 4 个）：" + "；".join(failed[:4])
        QMessageBox.information(self, "彻底删除", text)
        self.refresh()

    def _purge_all(self) -> None:
        if not self._rows:
            QMessageBox.information(self, "清空回收站", "回收站是空的。")
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("清空回收站")
        box.setText(
            f"回收站里 {len(self._rows)} 本书会全部彻底删除。\n\n"
            "本地文件和数据库记录真的删掉，无法恢复；云端文件默认一并删除，想留网盘备份可只删本地。"
        )
        cloud_btn = box.addButton("连云端一起删", QMessageBox.AcceptRole)
        local_btn = box.addButton("只删本地", QMessageBox.DestructiveRole)
        box.addButton("取消", QMessageBox.RejectRole)
        box.setDefaultButton(cloud_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked is cloud_btn:
            purger = self._cloud_purger()
            try:
                self.ctx.backup_mirror.delete_backup_for_books([r["book_id"] for r in self._rows])
            except Exception as exc:  # noqa: BLE001
                from ..core.logs import get_logger
                get_logger().warning("备份盘跟随删除失败", exc_info=True)
        elif clicked is local_btn:
            purger = None
        else:
            return
        result = self.ctx.library.purge_all_trash(
            self.ctx.safety, self.ctx.library_root, delete_cloud=purger)
        text = f"已彻底删除 {result['books']} 本，删掉本地文件 {result['files']} 个。"
        if result.get("cloud"):
            text += f"\n云端文件删掉 {result['cloud']} 个。"
        if result["failed"]:
            text += "\n未完成：" + "；".join(result["failed"][:4])
        QMessageBox.information(self, "清空回收站", text)
        self.refresh()


# ================= 归档备份 =================
class _RefreshArchiveWorker(QThread):
    """后台核对归档条目与当前库元数据，避免全量遍历卡住界面线程。"""

    progress = Signal(int, int)
    finished_with = Signal(object)

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._stop = False

    def request_stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        try:
            result = self.ctx.archive.refresh_entries(
                progress=lambda i, t: self.progress.emit(i, t),
                dry_run=False,
            )
        except Exception as exc:  # noqa: BLE001
            result = {"error": f"归档刷新异常：{exc}", "total": 0, "in_sync": 0,
                      "changed": 0, "replaced": 0, "remote_only": 0, "missing": 0,
                      "samples": [], "failed": []}
        self.finished_with.emit(result)


class ArchivePage(BasePage):
    """本地 ZIP 归档库：按完结状态 × A-Z/# 分包，查统计和完整性。全程不动网盘。"""

    def __init__(self, ctx):
        super().__init__(ctx)
        header = QHBoxLayout()
        title = QLabel("本地归档库")
        title.setObjectName("title")
        header.addWidget(title)
        header.addStretch(1)
        open_btn = QPushButton("打开归档目录")
        open_btn.clicked.connect(lambda: open_folder(self.ctx.archive.root()))
        header.addWidget(open_btn)
        refresh_btn = QPushButton("刷新")
        refresh_btn.clicked.connect(self._force_refresh)
        header.addWidget(refresh_btn)
        self.root.addLayout(header)

        self.status_hint = QLabel("")
        self.status_hint.setObjectName("hint")
        self.status_hint.setWordWrap(True)
        self.root.addWidget(self.status_hint)

        hint = QLabel(
            "书库里的书归档后会进这里："
            "Archive/已完结|未完结|完结未知 下各有 A.zip…Z.zip，数字和符号归 #.zip；"
            "每个包内平铺文件，并带一份 _包内索引.json，离开软件也能查。"
            "ZIP 使用 Deflate 6；归档成功后本地副本保留 3 天再自动删除，书库记录与云端副本保留。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.root.addWidget(hint)

        self.table = make_table(["压缩包", "大小", "修改时间", "条目"], [240, 110, 170, 90])
        self.table.setMinimumHeight(200)
        self.root.addWidget(self.table)

        buttons = QHBoxLayout()
        verify_btn = QPushButton("校验归档完整性")
        verify_btn.setToolTip("双向校验：ZIP 本体能否解压 + 全局索引与包内条目是否对得上；只检测不修复")
        verify_btn.clicked.connect(self._verify)
        buttons.addWidget(verify_btn)
        clean_btn = QPushButton("清理临时文件")
        clean_btn.setToolTip("清掉上次中断遗留的 .tmp.zip 和 _tmp 暂存目录")
        clean_btn.clicked.connect(self._cleanup)
        buttons.addWidget(clean_btn)
        buttons.addStretch(1)
        self.pending_label = QLabel("")
        self.pending_label.setObjectName("hint")
        buttons.addWidget(self.pending_label)
        self.root.addLayout(buttons)

        house = QHBoxLayout()
        refresh_entry_btn = QPushButton("刷新归档条目")
        refresh_entry_btn.setToolTip("按书库当前元数据回刷归档包内标题/作者/完结/分类/包路径；先预览差异")
        refresh_entry_btn.clicked.connect(self._refresh_entries)
        house.addWidget(refresh_entry_btn)
        house.addStretch(1)
        self.root.addLayout(house)

        self._action_buttons = [verify_btn, clean_btn, refresh_entry_btn]

        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setMinimumHeight(180)
        self.report.setPlaceholderText("校验结果会写在这里")
        self.root.addWidget(self.report, 1)

        available, why = self.ctx.archive.available()
        if not available:
            for button in self._action_buttons:
                button.setEnabled(False)
            self.status_hint.setText("ZIP 归档引擎不可用。\n" + why)
        else:
            self.status_hint.setText(why)

    def _force_refresh(self) -> None:
        self._force_next = True
        self.refresh()

    def refresh(self) -> None:
        # 归档页每 2 秒被主窗口 tick 刷一次，archive.stats() 要读磁盘，
        # 10 秒内直接复用上次结果，点「刷新」按钮才强制重读。
        now = time.time()
        cache = getattr(self, "_stats_cache", None)
        if cache is not None and now - cache[0] < 10 and not getattr(self, "_force_next", False):
            stats = cache[1]
        else:
            try:
                stats = self.ctx.archive.stats()
            except Exception as exc:  # noqa: BLE001
                self.status_hint.setText(f"读取归档目录失败：{exc}")
                return
            self._stats_cache = (now, stats)
            self._force_next = False
        rows = stats["archives"]
        self.table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            fill_row(
                self.table, index,
                [row["name"], human_size(row["size"]), row["mtime"].strftime("%Y-%m-%d %H:%M"),
                 row.get("entries", "")],
            )
        self.pending_label.setText(
            f"索引 {stats['books']} 本 ｜ 包 {len(rows)} 个"
        )
        if not rows:
            self.report.setPlainText(f"归档目录还是空的：{stats['root']}")

    def _progress_dialog(self, title: str) -> tuple[QProgressDialog, dict]:
        progress = QProgressDialog("准备…", "取消", 0, 100, self)
        progress.setWindowTitle(title)
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setValue(0)
        state = {"cancelled": False}
        return progress, state

    def _verify(self) -> None:
        available, why = self.ctx.archive.available()
        if not available:
            QMessageBox.warning(self, "归档不可用", why)
            return
        progress, state = self._progress_dialog("校验归档完整性")

        def on_progress(value: int, text: str) -> None:
            progress.setValue(min(value, 100))
            progress.setLabelText(text)
            QApplication.processEvents()
            if progress.wasCanceled():
                state["cancelled"] = True

        try:
            report = self.ctx.archive.verify(on_progress)
        except Exception as exc:  # noqa: BLE001
            progress.close()
            self.report.setPlainText(f"校验失败：{exc}")
            return
        progress.close()
        lines = [f"校验时间：{report['checked_at']}", f"检查压缩包：{len(report.get('archives') or [])} 个"]
        for item in report.get("archives") or []:
            lines.append(f"· {item['name']}：{'正常' if item['ok'] else '有问题'}"
                         + (f"，{item['entries']} 条" if item.get("entries") else "")
                         + (f"（{item['error']}）" if item.get("error") else ""))
        if report.get("issues"):
            lines.append("")
            lines.append(f"发现 {len(report['issues'])} 个问题（只检测不修复，需要你手动处理）：")
            lines.extend("  - " + issue for issue in report["issues"])
        else:
            lines.append("")
            lines.append("索引与包内条目完全一致，没有问题。")
        self.report.setPlainText("\n".join(lines))

    def _split(self) -> None:
        available, why = self.ctx.archive.available()
        if not available:
            QMessageBox.warning(self, "归档不可用", why)
            return
        root = self.ctx.archive.root()
        candidates = [g for g in ("A-G", "H-N", "O-Z") if (root / f"{g}.7z").exists()]
        if not candidates:
            QMessageBox.information(self, "拆分", "归档目录里没有 A-G / H-N / O-Z 这类区间包可拆。")
            return
        group, ok = QInputDialog.getItem(self, "拆分归档分组包", "选择要拆的包（拆完源包不删，你自己确认后再删）：",
                                         candidates, 0, False)
        if not ok or not group:
            return
        if QMessageBox.question(
            self, "拆分归档分组包",
            f"把 {group}.7z 按首字母拆成单个小包（如 A.7z / B.7z…）？\n\n"
            "· 每个小包都会重新做一遍完整性测试，通过才落盘\n"
            f"· {group}.7z 原包不会自动删，确认无误后你自己删\n",
        ) != QMessageBox.Yes:
            return
        progress, state = self._progress_dialog("拆分归档分组包")

        def on_progress(value: int, text: str) -> None:
            progress.setValue(min(value, 100))
            progress.setLabelText(text)
            QApplication.processEvents()
            if progress.wasCanceled():
                state["cancelled"] = True

        try:
            result = self.ctx.archive.split_group(group, on_progress)
        except Exception as exc:  # noqa: BLE001
            progress.close()
            self.report.setPlainText(f"拆分失败（源包与索引都没动）：{exc}")
            return
        progress.close()
        lines = [f"拆分 {group}.7z 完成："]
        if result["made"]:
            lines.append("· 生成：" + "、".join(result["made"]))
        if result["skipped"]:
            lines.append("· 跳过：" + "；".join(result["skipped"][:6]))
        if result["failed"]:
            lines.append("· 失败（对应条目留在原包）：" + "；".join(result["failed"][:6]))
        lines.append("")
        lines.append(f"源包 {group}.7z 还在，确认新包没问题后自己删。")
        self.report.setPlainText("\n".join(lines))
        self.refresh()

    def _cleanup(self) -> None:
        try:
            removed = self.ctx.archive.cleanup_tmp()
        except Exception as exc:  # noqa: BLE001
            self.report.setPlainText(f"清理失败：{exc}")
            return
        self.report.setPlainText(f"已清理临时文件 {removed} 处。")
        self.refresh()

    # ---------- 归档条目刷新 ----------
    def _refresh_entries(self) -> None:
        available, why = self.ctx.archive.available()
        if not available:
            QMessageBox.warning(self, "归档不可用", why)
            return
        if QMessageBox.question(
            self, "刷新归档条目",
            "按书库当前元数据回刷归档包内条目（标题/作者/完结/分类/字母/包路径/文件名）。\n\n"
            "· 先做一次差异预览，确认无误再实刷\n"
            "· 纯云端副本（本地取不到文件）的书跳过\n\n开始核对？",
        ) != QMessageBox.Yes:
            return
        progress, _state = self._progress_dialog("刷新归档条目")
        worker = _RefreshArchiveWorker(self.ctx)

        def on_progress(value: int, text: str) -> None:
            progress.setValue(min(value, 100))
            progress.setLabelText(text)
            QApplication.processEvents()
            if progress.wasCanceled():
                worker.request_stop()

        worker.progress.connect(on_progress)

        def on_done(report: dict) -> None:
            progress.close()
            self._render_refresh(report)
            self.refresh()

        worker.finished_with.connect(on_done)
        self._refresh_worker = worker
        worker.start()

    def _render_refresh(self, r: dict) -> None:
        if r.get("error"):
            self.report.setPlainText(f"刷新失败：{r['error']}")
            return
        lines = [
            f"归档条目 {r['total']} 条：一致 {r['in_sync']}，待更新 {r['changed']}，"
            f"已回刷 {r['replaced']}，纯云端 {r['remote_only']}，缺失 {r['missing']}",
        ]
        if r.get("samples"):
            lines.append("")
            for s in r["samples"][:20]:
                diff = "、".join(s["diff"])
                lines.append(f"· 《{s['title']}》 {s['author']}：{diff}")
                if s.get("old") != s.get("new"):
                    lines.append(f"    包：{s['old']} → {s['new']}")
        if r.get("failed"):
            lines.append("")
            lines.append(f"失败 {len(r['failed'])}：")
            for f in r["failed"][:10]:
                lines.append(f"  - {f}")
        self.report.setPlainText("\n".join(lines))


# ================= 待删除区 =================
class PendingDeletePage(BasePage):
    """导入完成后登记在册、等用户拍板才真删的文件（主要是原始压缩包）。"""

    def __init__(self, ctx):
        super().__init__(ctx)
        header = QHBoxLayout()
        title = QLabel("待删除区")
        title.setObjectName("title")
        header.addWidget(title)
        header.addStretch(1)
        self.root.addLayout(header)

        hint = QLabel(
            "导入跑完后，原始压缩包不会自己消失：它被挪到 PendingDelete 并登记哈希，在这里等你确认。"
            "只有「彻底删除选中」会真删，删之前会核对哈希，文件被改过就拒绝删。"
            "只管本地中转文件，网盘上的东西一概不碰。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.root.addWidget(hint)

        self.table = make_table(
            ["文件名", "大小", "登记时间", "原因", "文件状态"],
            [420, 100, 170, 320, 130],
        )
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.root.addWidget(self.table)

        buttons = QHBoxLayout()
        purge_btn = QPushButton("彻底删除选中")
        purge_btn.clicked.connect(self._purge)
        buttons.addWidget(purge_btn)
        stale_btn = QPushButton("清理失效记录")
        stale_btn.clicked.connect(self._clean_stale)
        buttons.addWidget(stale_btn)
        open_btn = QPushButton("打开所在位置")
        open_btn.clicked.connect(self._open_dir)
        buttons.addWidget(open_btn)
        refresh_btn = QPushButton("刷新")
        refresh_btn.clicked.connect(self.refresh)
        buttons.addWidget(refresh_btn)
        buttons.addStretch(1)
        self.count_label = QLabel("")
        self.count_label.setObjectName("hint")
        buttons.addWidget(self.count_label)
        self.root.addLayout(buttons)

        self._rows: list[dict] = []

    @staticmethod
    def _human(size: int) -> str:
        mb = (size or 0) / 1048576
        return f"{mb:.1f} MB" if mb >= 1 else f"{max(1, (size or 0) // 1024)} KB"

    def refresh(self) -> None:
        items = self.ctx.safety.pending_delete_items()
        items.sort(key=lambda info: info.get("created_at") or "", reverse=True)
        self._rows = items
        self.table.setRowCount(len(items))
        live_total = 0
        for index, info in enumerate(items):
            name = Path(info["rel"]).name
            if info["exists"]:
                live_total += int(info.get("size") or 0)
            fill_row(
                self.table, index,
                [name, self._human(int(info.get("size") or 0)),
                 (info.get("created_at") or "").replace("T", " "),
                 info.get("reason") or "",
                 "在，待确认" if info["exists"] else "文件已不在"],
                payload=index,
            )
        live = sum(1 for info in items if info["exists"])
        self.count_label.setText(f"登记 {len(items)} 个 / 实际占 {live} 个，合计 {self._human(live_total)}")

    def _selected(self) -> list[dict]:
        rows = sorted({index.row() for index in self.table.selectedIndexes()
                       if index.row() < len(self._rows)})
        return [self._rows[row] for row in rows]

    def _purge(self) -> None:
        rows = self._selected()
        if not rows:
            QMessageBox.information(self, "彻底删除", "请先在列表里选中要删的条目（Ctrl/Shift 可多选）。")
            return
        live = [row for row in rows if row["exists"]]
        if not live:
            QMessageBox.information(
                self, "彻底删除",
                "选中的条目文件都已经不在了，用「清理失效记录」把脏记录清掉就行。")
            return
        total = self._human(sum(int(row.get("size") or 0) for row in live))
        if QMessageBox.question(
            self, "彻底删除",
            f"彻底删除这 {len(live)} 个文件？合计 {total}。\n"
            + "\n".join("· " + Path(row["rel"]).name for row in live[:6])
            + ("\n…" if len(live) > 6 else "")
            + "\n\n删掉就找不回来了（网盘副本不受影响）。",
        ) != QMessageBox.Yes:
            return
        done, freed, failed = 0, 0, []
        for row in live:
            try:
                if self.ctx.safety.delete_pending(
                    row["path"], reason="用户在待删除区确认删除",
                    task_id=row.get("task_id") or "",
                ):
                    done += 1
                    freed += int(row.get("size") or 0)
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{Path(row['rel']).name}：{exc}")
        text = f"已删除 {done} 个，腾出 {self._human(freed)}。"
        if failed:
            text += f"\n未完成 {len(failed)} 个（列前 4 个）：" + "；".join(failed[:4])
        QMessageBox.information(self, "彻底删除", text)
        self.refresh()

    def _clean_stale(self) -> None:
        stale = [info for info in self._rows if not info["exists"]]
        if not stale:
            QMessageBox.information(self, "清理失效记录", "没有失效记录，清单是干净的。")
            return
        removed = 0
        for info in stale:
            try:
                self.ctx.safety.delete_pending(info["path"], reason="清理已失效的登记")
                removed += 1
            except Exception:  # noqa: BLE001
                continue
        QMessageBox.information(self, "清理失效记录", f"已清掉 {removed} 条失效登记。")
        self.refresh()

    def _open_dir(self) -> None:
        rows = self._selected() or self._rows[:1]
        if not rows:
            open_folder(self.ctx.config.dir("pending_delete"))
            return
        open_folder(Path(rows[0]["path"]).parent)


# ================= 密码库 =================
class PasswordPage(BasePage):
    def __init__(self, ctx):
        super().__init__(ctx)
        header = QHBoxLayout()
        title = QLabel("压缩包密码库")
        title.setObjectName("title")
        header.addWidget(title)
        header.addStretch(1)
        self.root.addLayout(header)
        hint = QLabel(
            "密码经主密码派生密钥加密后存入数据库，明文不会写入日志。忘记主密码则无法恢复。\n"
            "顺序就是试密码的先后：可按 Ctrl/Shift 多选后拖拽整块调整，或选中后点上移/下移/置顶/置底。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.root.addWidget(hint)

        self.table = make_table(
            ["密码", "备注", "来源", "成功", "尝试"], [200, 220, 260, 60, 60],
            table_cls=PasswordOrderTable,
        )
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setDragEnabled(True)
        self.table.setAcceptDrops(True)
        self.table.setDragDropMode(QAbstractItemView.InternalMove)
        self.table.setDefaultDropAction(Qt.MoveAction)
        self.table.setDropIndicatorShown(True)
        self.table.order_changed.connect(self._apply_order)
        self.root.addWidget(self.table)

        buttons = QHBoxLayout()
        add_btn = QPushButton("新增")
        add_btn.setObjectName("primary")
        add_btn.clicked.connect(self._add)
        buttons.addWidget(add_btn)
        bulk_btn = QPushButton("批量粘贴")
        bulk_btn.setToolTip("一次粘多行，每行一个密码；想加备注就写「密码 | 备注」。重复密码会自动合并，不再新增一条")
        bulk_btn.clicked.connect(self._bulk_add)
        buttons.addWidget(bulk_btn)
        edit_btn = QPushButton("编辑")
        edit_btn.clicked.connect(self._edit)
        buttons.addWidget(edit_btn)
        del_btn = QPushButton("删除")
        del_btn.setObjectName("danger")
        del_btn.clicked.connect(self._delete)
        buttons.addWidget(del_btn)
        up_btn = QPushButton("上移选中")
        up_btn.setToolTip("选中一行或多行（Ctrl/Shift），整块上移一格")
        up_btn.clicked.connect(lambda: self._move(True))
        buttons.addWidget(up_btn)
        down_btn = QPushButton("下移选中")
        down_btn.setToolTip("选中一行或多行（Ctrl/Shift），整块下移一格")
        down_btn.clicked.connect(lambda: self._move(False))
        buttons.addWidget(down_btn)
        top_btn = QPushButton("置顶")
        top_btn.setToolTip("把选中的一行或多行移到最前面")
        top_btn.clicked.connect(lambda: self._move_edge(True))
        buttons.addWidget(top_btn)
        bottom_btn = QPushButton("置底")
        bottom_btn.setToolTip("把选中的一行或多行移到最后面")
        bottom_btn.clicked.connect(lambda: self._move_edge(False))
        buttons.addWidget(bottom_btn)
        copy_btn = QPushButton("复制密码")
        copy_btn.clicked.connect(self._copy)
        buttons.addWidget(copy_btn)
        self.unlock_btn = QPushButton("密码库已解锁" if ctx.vault.unlocked else "解锁密码库")
        self.unlock_btn.clicked.connect(self._unlock)
        buttons.addWidget(self.unlock_btn)
        self.show_pwd = QCheckBox("显示密码")
        self.show_pwd.stateChanged.connect(lambda _: self.refresh())
        buttons.addWidget(self.show_pwd)
        buttons.addStretch(1)
        self.root.addLayout(buttons)
        self._entries: list[dict] = []

    def refresh(self) -> None:
        if getattr(self.table, "_dragging", False):
            return   # 正在拖拽排序时别重建表格，松手后再刷
        try:
            entries = self.ctx.passwords.list_entries()
        except Exception:  # noqa: BLE001
            entries = []
        self._entries = entries
        self.table.setRowCount(len(entries))
        reveal = bool(self.show_pwd.isChecked()) if hasattr(self, "show_pwd") else False
        for index, entry in enumerate(entries):
            shown = entry["password"] if reveal else ("●" * 8 if entry["password"] else "")
            fill_row(self.table, index, [
                shown or "（未解锁）",
                entry["note"], entry["source"],
                entry["success_count"], entry["try_count"],
            ], payload=entry["id"])

    def _unlock(self) -> None:
        if self.ctx.vault.unlocked:
            QMessageBox.information(self, "已解锁", "密码库已经解锁，可以直接查看和新增密码。")
            return
        from .dialogs import VaultDialog

        dialog = VaultDialog(self.ctx, self)
        if dialog.exec() == QDialog.Accepted:
            self.unlock_btn.setText("密码库已解锁")
            self.refresh()

    def _selected(self) -> dict | None:
        row = self.table.currentRow()
        return self._entries[row] if 0 <= row < len(self._entries) else None

    def _selected_entries(self) -> list[dict]:
        rows = sorted({index.row() for index in self.table.selectedIndexes()})
        if not rows and self.table.currentRow() >= 0:
            rows = [self.table.currentRow()]
        return [self._entries[row] for row in rows if 0 <= row < len(self._entries)]

    def _apply_order(self, entry_ids: list[int]) -> None:
        if not entry_ids:
            return
        self.ctx.passwords.reorder(entry_ids)
        self.refresh()

    def _select_entries(self, entry_ids: set[int]) -> None:
        self.table.clearSelection()
        for row, entry in enumerate(self._entries):
            if entry["id"] in entry_ids and self.table.item(row, 0) is not None:
                self.table.item(row, 0).setSelected(True)

    def _add(self) -> None:
        if not self.ensure_vault_unlocked("新增压缩包密码需要用主密码加密保存。"):
            return
        dialog = PasswordEntryDialog(None, self)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        if not values["password"]:
            QMessageBox.warning(self, "密码为空", "请输入密码。")
            return
        entry_id, _merged = self.ctx.passwords.add_or_merge(
            values["password"], values["note"], values["source"]
        )
        self.refresh()
        self._select_entries({entry_id})

    def _bulk_add(self) -> None:
        if not self.ensure_vault_unlocked("批量新增压缩包密码需要用主密码加密保存。"):
            return
        text = ask_multiline(
            self, "批量粘贴密码",
            "一行一个密码；想带备注就写「密码 | 备注」（竖线用中文｜也行）。空行和 # 开头的注释会跳过。",
            "XIUSE\nxiuse\n羞射\nfollowland | 12月1更包名里带的",
        )
        if text is None:
            return
        added, merged, bad = 0, 0, []
        for password, note in parse_bulk_lines(text):
            try:
                _entry_id, was_merged = self.ctx.passwords.add_or_merge(
                    password, note=note or "批量粘贴", source="批量粘贴"
                )
                if was_merged:
                    merged += 1
                else:
                    added += 1
            except Exception as exc:  # noqa: BLE001
                bad.append(f"{password}：{exc}")
        self.refresh()
        message = f"新增 {added} 条"
        if merged:
            message += f"，重复自动合并 {merged} 条"
        if bad:
            message += f"，失败 {len(bad)} 条\n" + "\n".join(bad[:5])
        QMessageBox.information(self, "批量粘贴完成", message)

    def _edit(self) -> None:
        entry = self._selected()
        if not entry:
            return
        if not self.ensure_vault_unlocked("编辑压缩包密码需要用主密码重新加密保存。"):
            return
        dialog = PasswordEntryDialog(entry, self)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        self.ctx.passwords.update(entry["id"], values["password"] or None, values["note"], values["source"])
        self.refresh()

    def _delete(self) -> None:
        entries = self._selected_entries()
        if not entries:
            return
        if len(entries) == 1:
            question = "确定删除这条密码记录？"
        else:
            question = f"确定删除选中的 {len(entries)} 条密码记录？"
        if QMessageBox.question(self, "删除密码", question) != QMessageBox.Yes:
            return
        for entry in entries:
            self.ctx.passwords.remove(entry["id"])
        self.refresh()

    def _move(self, up: bool) -> None:
        entries = self._selected_entries()
        if not entries:
            return
        ids = [entry["id"] for entry in self._entries]
        rows = [index for index, entry in enumerate(self._entries)
                if entry["id"] in {e["id"] for e in entries}]
        if not rows:
            return
        first, last = min(rows), max(rows)
        if up:
            if first <= 0:
                return
            before = first - 1
            new_ids = ids[:before] + ids[first:last + 1] + [ids[before]] + ids[last + 1:]
        else:
            if last >= len(ids) - 1:
                return
            after = last + 1
            new_ids = ids[:first] + [ids[after]] + ids[first:last + 1] + ids[after + 1:]
        self._apply_order(new_ids)
        self._select_entries({entry["id"] for entry in entries})

    def _move_edge(self, top: bool) -> None:
        entries = self._selected_entries()
        if not entries:
            return
        selected_ids = {entry["id"] for entry in entries}
        ids = [entry["id"] for entry in self._entries]
        moved = [entry_id for entry_id in ids if entry_id in selected_ids]
        rest = [entry_id for entry_id in ids if entry_id not in selected_ids]
        new_ids = moved + rest if top else rest + moved
        if new_ids == ids:
            return
        self._apply_order(new_ids)
        self._select_entries(selected_ids)

    def _copy(self) -> None:
        entry = self._selected()
        if not entry or not entry.get("password"):
            return
        QGuiApplication.clipboard().setText(entry["password"])
        QMessageBox.information(self, "已复制", "密码已复制到剪贴板。")


# ================= 规则与词库 =================
class RulesPage(BasePage):
    def __init__(self, ctx):
        super().__init__(ctx)
        title = QLabel("正则规则与版本标记词库")
        title.setObjectName("title")
        self.root.addWidget(title)
        hint = QLabel(
            "改完词库或正则后，会弹窗问你要不要同步手机脚本。"
            "点「同步手机 JS」会把手机端 Scriptable JS 重新生成到本地 Mobile 目录，"
            "并上传到网盘 小说书库/手机脚本；手机上重新导入那份 js 就与电脑端规则一致。"
            "也可以随时在「书库 → 导出手机脚本」手动更新。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.root.addWidget(hint)

        split = QHBoxLayout()
        # 左侧：词库
        left = QGroupBox("版本标记词库")
        left_layout = QVBoxLayout(left)
        self.category = QComboBox()
        self.category.addItem("版本信息 version", "version")
        self.category.addItem("作品状态 status", "status")
        self.category.addItem("文件质量 quality", "quality")
        self.category.currentIndexChanged.connect(lambda _: self.refresh())
        left_layout.addWidget(self.category)
        self.tags = QListWidget()
        left_layout.addWidget(self.tags)
        tag_buttons = QHBoxLayout()
        add_tag = QPushButton("新增标记")
        add_tag.clicked.connect(self._add_tag)
        tag_buttons.addWidget(add_tag)
        del_tag = QPushButton("删除标记")
        del_tag.clicked.connect(self._del_tag)
        tag_buttons.addWidget(del_tag)
        left_layout.addLayout(tag_buttons)
        split.addWidget(left, 1)

        # 右侧：正则
        right = QGroupBox("文件名 / 章节清理正则")
        right_layout = QVBoxLayout(right)
        self.rules_table = make_table(["名称", "作用对象", "启用", "表达式"], [140, 80, 50, 320])
        right_layout.addWidget(self.rules_table)
        rule_buttons = QHBoxLayout()
        add_rule = QPushButton("新增规则")
        add_rule.clicked.connect(self._add_rule)
        rule_buttons.addWidget(add_rule)
        toggle_rule = QPushButton("启用/停用")
        toggle_rule.clicked.connect(self._toggle_rule)
        rule_buttons.addWidget(toggle_rule)
        del_rule = QPushButton("删除规则")
        del_rule.clicked.connect(self._del_rule)
        rule_buttons.addWidget(del_rule)
        right_layout.addLayout(rule_buttons)

        right_layout.addWidget(QLabel("正则测试实验室"))
        self.sample = QLineEdit()
        self.sample.setPlaceholderText("粘贴一个文件名样本，例如：三体 - 刘慈欣【精校版】www.abc.com.txt")
        right_layout.addWidget(self.sample)
        test_btn = QPushButton("测试")
        test_btn.clicked.connect(self._test)
        right_layout.addWidget(test_btn)
        self.test_result = QPlainTextEdit()
        self.test_result.setReadOnly(True)
        self.test_result.setMaximumHeight(110)
        right_layout.addWidget(self.test_result)
        split.addWidget(right, 1)
        self.root.addLayout(split)

        # 广告清洗：粘贴广告段自动生成规则；关键词兜底。头/尾/简介/完结判定共用。
        ad_box = QGroupBox("广告清洗（书头 / 书尾 / 简介提取 / 完结判定 通用）")
        ad_layout = QVBoxLayout(ad_box)
        ad_layout.addWidget(QLabel("粘贴一段广告原文，自动提炼候选规则；保存后这些话术在上述四处都会被剥掉。"))
        self.ad_input = QPlainTextEdit()
        self.ad_input.setPlaceholderText("例如：欢迎加入资源群 192605260，每日同步追更，网址 www.example.com")
        self.ad_input.setMaximumHeight(70)
        ad_layout.addWidget(self.ad_input)
        ad_btns = QHBoxLayout()
        self.ad_gen_btn = QPushButton("从广告段生成规则")
        self.ad_gen_btn.clicked.connect(self._generate_ad_rule)
        ad_btns.addWidget(self.ad_gen_btn)
        ad_btns.addStretch(1)
        ad_layout.addLayout(ad_btns)

        kw_row = QHBoxLayout()
        self.ad_keywords_list = QListWidget()
        self.ad_keywords_list.setMaximumHeight(90)
        kw_row.addWidget(self.ad_keywords_list, 1)
        kw_btns = QVBoxLayout()
        self.ad_add_kw = QPushButton("新增关键词")
        self.ad_add_kw.clicked.connect(self._add_ad_keyword)
        self.ad_del_kw = QPushButton("删除关键词")
        self.ad_del_kw.clicked.connect(self._del_ad_keyword)
        kw_btns.addWidget(self.ad_add_kw)
        kw_btns.addWidget(self.ad_del_kw)
        kw_btns.addStretch(1)
        kw_row.addLayout(kw_btns)
        ad_layout.addLayout(kw_row)
        self.root.addWidget(ad_box)

        self._rules: list[dict] = []

    def refresh(self) -> None:
        category = self.category.currentData()
        self.tags.clear()
        for tag in self.ctx.rules.lexicon.get(category, []):
            self.tags.addItem(tag)
        self._rules = self.ctx.rules.rules
        self.rules_table.setRowCount(len(self._rules))
        for index, rule in enumerate(self._rules):
            target = rule.get("target", "")
            target_label = {
                "filename": "文件名", "chapter": "章节号",
                "chapter_title": "章节标题", "ad": "广告", "all": "全部",
            }.get(target, target)
            fill_row(self.rules_table, index, [
                rule.get("name", ""), target_label,
                "是" if rule.get("enabled", True) else "否", rule.get("pattern", ""),
            ], payload=rule.get("id", ""))
        self.ad_keywords_list.clear()
        for word in self.ctx.rules.ad_keywords:
            self.ad_keywords_list.addItem(word)

    def _add_tag(self) -> None:
        value = ask_text(self, "新增标记", "标记词（如：精校版 / 连载中）")
        if not value:
            return
        self.ctx.rules.add_tag(self.category.currentData(), value)
        self.refresh()

    def _del_tag(self) -> None:
        item = self.tags.currentItem()
        if not item:
            return
        self.ctx.rules.remove_tag(self.category.currentData(), item.text())
        self.refresh()

    def _add_rule(self) -> None:
        dialog = RuleDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        ok, message = self.ctx.rules.upsert_rule(dialog.values())
        if not ok:
            QMessageBox.warning(self, "规则无效", message)
        self.refresh()

    def _selected_rule(self) -> dict | None:
        row = self.rules_table.currentRow()
        return self._rules[row] if 0 <= row < len(self._rules) else None

    def _toggle_rule(self) -> None:
        rule = self._selected_rule()
        if not rule:
            return
        rule["enabled"] = not rule.get("enabled", True)
        self.ctx.rules.save()
        self.refresh()

    def _del_rule(self) -> None:
        rule = self._selected_rule()
        if not rule:
            return
        self.ctx.rules.delete_rule(rule.get("id", ""))
        self.refresh()

    def _add_ad_keyword(self) -> None:
        value = ask_text(self, "新增广告关键词", "词或短语（子串匹配，忽略大小写）")
        if not value:
            return
        self.ctx.rules.add_ad_keyword(value)
        self.refresh()

    def _del_ad_keyword(self) -> None:
        item = self.ad_keywords_list.currentItem()
        if not item:
            return
        self.ctx.rules.remove_ad_keyword(item.text())
        self.refresh()

    def _generate_ad_rule(self) -> None:
        raw = self.ad_input.toPlainText().strip()
        if not raw:
            QMessageBox.information(self, "生成规则", "先粘贴一段广告原文。")
            return
        result = generate_ad_rule(raw)
        dialog = AdRulePreviewDialog(self, raw, result)
        if dialog.exec() != QDialog.Accepted:
            return
        if dialog.save_kind == "rule" and result.get("pattern"):
            ok, msg = self.ctx.rules.upsert_rule({
                "name": f"广告规则：{(result.get('keyword') or '自定义')[:12]}",
                "target": "ad",
                "pattern": result["pattern"],
                "replacement": "",
                "enabled": True,
                "priority": 100,
            })
            if not ok:
                QMessageBox.warning(self, "规则无效", msg)
        elif dialog.save_kind == "keyword" and result.get("keyword"):
            self.ctx.rules.add_ad_keyword(result["keyword"])
        self.ad_input.clear()
        self.refresh()

    def _test(self) -> None:
        text = self.sample.text().strip()
        if not text:
            return
        output = self.ctx.rules.apply(text, "filename")
        self.test_result.setPlainText(f"处理后：{output}\n\n共命中 {len(self.ctx.rules.enabled_rules('filename'))} 条启用规则")


class RuleDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("新增正则规则")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit()
        form.addRow("名称", self.name)
        self.target = QComboBox()
        self.target.addItem("文件名 filename", "filename")
        self.target.addItem("章节号规范 chapter", "chapter")
        self.target.addItem("章节标题识别 chapter_title", "chapter_title")
        self.target.addItem("广告文本 ad", "ad")
        self.target.addItem("全部 all", "all")
        form.addRow("作用对象", self.target)
        self.pattern = QLineEdit()
        self.pattern.setPlaceholderText(r"例如：\s*【.*?】")
        form.addRow("正则表达式", self.pattern)
        self.replacement = QLineEdit()
        form.addRow("替换为", self.replacement)
        layout.addLayout(form)
        hint = QLabel("嵌套量词如 (a+)+ 会被拒绝执行，避免卡死程序。")
        hint.setObjectName("hint")
        layout.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> dict:
        return {
            "name": self.name.text().strip() or "自定义规则",
            "target": self.target.currentData(),
            "pattern": self.pattern.text(),
            "replacement": self.replacement.text(),
            "enabled": True,
            "priority": 100,
        }


class AdRulePreviewDialog(QDialog):
    """粘贴广告段生成候选后的确认窗：预览命中范围，人工选择存为正则还是关键词。"""

    def __init__(self, parent, raw: str, result: dict):
        super().__init__(parent)
        self.setWindowTitle("广告规则预览确认")
        self.setMinimumWidth(560)
        self.save_kind = ""
        self._result = result

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("原文："))
        original = QPlainTextEdit()
        original.setReadOnly(True)
        original.setPlainText(raw)
        original.setMaximumHeight(80)
        layout.addWidget(original)

        reason = QLabel(result.get("reason") or "")
        reason.setObjectName("hint")
        reason.setWordWrap(True)
        layout.addWidget(reason)

        form = QFormLayout()
        self.pattern_view = QLineEdit(result.get("pattern") or "")
        self.pattern_view.setReadOnly(True)
        form.addRow("候选正则", self.pattern_view)
        self.keyword_view = QLineEdit(result.get("keyword") or "")
        self.keyword_view.setReadOnly(True)
        form.addRow("退化关键词", self.keyword_view)
        layout.addLayout(form)

        # 自测：候选正则在原文上是否命中
        hit = "未生成可用正则"
        if result.get("pattern"):
            try:
                hit = "原文命中 ✓" if re.search(result["pattern"], raw, re.I) else "原文未命中 ✗"
            except re.error as exc:
                hit = f"正则错误：{exc}"
        self.status = QLabel(hit)
        layout.addWidget(self.status)

        note = QLabel("正则只保留固定话术做锚点，群号/网址/数字已换成通配；保存后作用于书头、书尾、简介和完结判定。")
        note.setObjectName("hint")
        note.setWordWrap(True)
        layout.addWidget(note)

        buttons = QDialogButtonBox()
        self.btn_rule = buttons.addButton("存为广告正则", QDialogButtonBox.AcceptRole)
        self.btn_keyword = buttons.addButton("存为关键词", QDialogButtonBox.AcceptRole)
        buttons.addButton("取消", QDialogButtonBox.RejectRole)
        self.btn_rule.setEnabled(bool(result.get("pattern")))
        self.btn_keyword.setEnabled(bool(result.get("keyword")))
        self.btn_rule.clicked.connect(lambda: self._choose("rule"))
        self.btn_keyword.clicked.connect(lambda: self._choose("keyword"))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _choose(self, kind: str) -> None:
        self.save_kind = kind
        self.accept()


# ================= 日志 =================
class LogsPage(BasePage):
    def __init__(self, ctx):
        super().__init__(ctx)
        header = QHBoxLayout()
        title = QLabel("日志中心")
        title.setObjectName("title")
        header.addWidget(title)
        header.addStretch(1)
        self.level = QComboBox()
        self.level.addItem("全部级别", "")
        for level in ("INFO", "WARNING", "ERROR"):
            self.level.addItem(level, level)
        self.level.currentIndexChanged.connect(lambda _: self.refresh())
        header.addWidget(self.level)
        self.keyword = QLineEdit()
        self.keyword.setPlaceholderText("搜索关键词")
        self.keyword.setFixedWidth(200)
        self.keyword.textChanged.connect(lambda _: self.refresh())
        header.addWidget(self.keyword)
        self.root.addLayout(header)

        self.table = make_table(["时间", "级别", "模块", "动作", "内容"], [150, 70, 120, 140, 520])
        self.root.addWidget(self.table)

        buttons = QHBoxLayout()
        export_btn = QPushButton("导出诊断日志")
        export_btn.clicked.connect(self._export)
        buttons.addWidget(export_btn)
        open_btn = QPushButton("打开日志文件目录")
        open_btn.clicked.connect(lambda: open_folder(self.ctx.config.dir("database") / "logs"))
        buttons.addWidget(open_btn)
        buttons.addStretch(1)
        self.root.addLayout(buttons)

    def refresh(self) -> None:
        from ..db.models import LogRecord

        level = self.level.currentData()
        keyword = self.keyword.text().strip()
        with self.ctx.db.session() as s:
            query = s.query(LogRecord).order_by(LogRecord.ts.desc())
            if level:
                query = query.filter(LogRecord.level == level)
            rows = query.limit(400).all()
            items = [
                {"ts": r.ts, "level": r.level, "module": r.module, "action": r.action, "message": r.message}
                for r in rows
            ]
        if keyword:
            items = [i for i in items if keyword in i["message"] or keyword in i["module"]]
        self.table.setRowCount(len(items))
        for index, item in enumerate(items):
            fill_row(self.table, index, [
                item["ts"].strftime("%m-%d %H:%M:%S") if item["ts"] else "",
                item["level"], item["module"], item["action"], item["message"][:400],
            ])
            if item["level"] == "ERROR":
                for col in range(5):
                    self.table.item(index, col).setForeground(QColor(palette()["failed_text"]))

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出诊断日志", str(Path.home() / "novelcloud_diag.txt"), "*.txt")
        if not path:
            return
        lines = []
        for row in range(self.table.rowCount()):
            lines.append("\t".join(self.table.item(row, col).text() for col in range(5)))
        Path(path).write_text("\n".join(lines), encoding="utf-8")
        QMessageBox.information(self, "导出完成", f"已导出 {len(lines)} 条日志。")


# ================= 设置 =================
class SettingsPage(BasePage):
    def __init__(self, ctx):
        super().__init__(ctx)
        title = QLabel("设置")
        title.setObjectName("title")
        self.root.addWidget(title)

        look_box = QGroupBox("外观")
        look_layout = QFormLayout(look_box)
        self.theme_combo = QComboBox()
        self.theme_combo.addItem("跟随系统", "system")
        self.theme_combo.addItem("日间 · 纸面", "light")
        self.theme_combo.addItem("夜间 · 石墨", "dark")
        self.theme_combo.setFixedWidth(240)
        current_theme = str(ctx.config.get("theme_mode", "system") or "system")
        index = self.theme_combo.findData(current_theme)
        self.theme_combo.setCurrentIndex(index if index >= 0 else 0)
        self.theme_combo.currentIndexChanged.connect(self._apply_theme_choice)
        look_layout.addRow("配色", self.theme_combo)
        hint = QLabel("只换配色表，不重建列表；切换时只重绘可见区域，不影响日常滚动与筛选。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        look_layout.addRow("", hint)
        self.root.addWidget(look_box)

        dirs_box = QGroupBox("目录配置（数据目录与各工作目录可分别指向不同磁盘）")
        dirs_layout = QFormLayout(dirs_box)
        self.data_root = QLineEdit(str(ctx.config.data_root))
        row = QHBoxLayout()
        row.addWidget(self.data_root)
        browse = QPushButton("更改…")
        browse.clicked.connect(self._change_root)
        row.addWidget(browse)
        wrap = QWidget()
        wrap.setLayout(row)
        dirs_layout.addRow("数据根目录", wrap)
        for key, label in (
            ("inbox", "待导入 Inbox"), ("processed", "已处理 Processed"), ("failed", "导入失败 ImportFailed"),
            ("temp", "临时目录 Temp"), ("pending_delete", "待删除 PendingDelete"),
            ("library", "本地资料 Library"), ("database", "数据库 Database"), ("backup", "软件备份 Backup"),
        ):
            value = QLineEdit(str(ctx.config.dir(key)))
            value.setReadOnly(True)
            dirs_layout.addRow(label, value)
        # 上传失败导出目录：可自定义，目录不存在会自动创建；留空 = 数据目录\UploadFailed
        self.export_failed_dir = QLineEdit(str(ctx.config.get("export_failed_dir", "") or ""))
        self.export_failed_dir.setPlaceholderText(f"留空 = {ctx.config.dir('upload_failed')}")
        export_row = QHBoxLayout()
        export_row.addWidget(self.export_failed_dir)
        export_pick = QPushButton("选择…")
        export_pick.clicked.connect(lambda: self._pick_dir(self.export_failed_dir, "选择上传失败导出目录"))
        export_row.addWidget(export_pick)
        export_wrap = QWidget()
        export_wrap.setLayout(export_row)
        dirs_layout.addRow("大文件上传失败导出目录", export_wrap)
        # 归档目录：ZIP 字母包放这里，留空 = 数据目录\Archive
        self.archive_root = QLineEdit(str(ctx.config.get("archive_root", "") or ""))
        self.archive_root.setPlaceholderText(f"留空 = {ctx.config.dir('archive')}")
        archive_row = QHBoxLayout()
        archive_row.addWidget(self.archive_root)
        archive_pick = QPushButton("选择…")
        archive_pick.clicked.connect(lambda: self._pick_dir(self.archive_root, "选择归档目录"))
        archive_row.addWidget(archive_pick)
        archive_wrap = QWidget()
        archive_wrap.setLayout(archive_row)
        dirs_layout.addRow("本地归档目录（ZIP 字母包）", archive_wrap)
        self.root.addWidget(dirs_box)

        run_box = QGroupBox("运行参数")
        run_layout = QFormLayout(run_box)
        self.concurrency = QSpinBox()
        self.concurrency.setRange(1, 16)
        self.concurrency.setValue(int(ctx.config.get("task_concurrency", 6)))
        self.concurrency.setToolTip(
            "同时跑几个任务。上传是「一个文件一个任务」，这个数字就是同时在传的文件数；"
            "调到 6~8 一般就够用，调太大容易被云盘限速"
        )
        run_layout.addRow("同时处理任务数", self.concurrency)
        self.stable_seconds = QSpinBox()
        self.stable_seconds.setRange(1, 600)
        self.stable_seconds.setValue(int(ctx.config.get("size_stable_seconds", 30)))
        run_layout.addRow("文件大小稳定判定（秒）", self.stable_seconds)
        self.min_free = QDoubleSpinBox()
        self.min_free.setRange(0, 100)
        self.min_free.setDecimals(1)
        self.min_free.setValue(float(ctx.config.get("min_free_gb", 1)))
        run_layout.addRow("磁盘最低剩余（GB）", self.min_free)
        self.retain_days = QSpinBox()
        self.retain_days.setRange(0, 365)
        self.retain_days.setValue(int(ctx.config.get("retain_local_days", 3)))
        run_layout.addRow("本地文件保留天数", self.retain_days)
        self.log_retain_days = QSpinBox()
        self.log_retain_days.setRange(0, 365)
        self.log_retain_days.setToolTip("审计日志在数据库里保留多少天；0 = 不自动清理。超期日志每天启动时清一次")
        self.log_retain_days.setValue(int(ctx.config.get("log_retain_days", 14)))
        run_layout.addRow("日志保留天数", self.log_retain_days)
        self.auto_clean = QCheckBox("上传校验通过后，到期自动清理本地副本（本地只当中转，连空文件夹一起删）")
        self.auto_clean.setChecked(bool(ctx.config.get("auto_clean_local", True)))
        run_layout.addRow("自动清理", self.auto_clean)
        self.upload_backend = QComboBox()
        self.upload_backend.addItem("自动（小文件 WebDAV，大文件/批量客户端）", "auto")
        self.upload_backend.addItem("只用 WebDAV（慢，受 2MB 网关限制）", "webdav")
        self.upload_backend.addItem("只用 Cloudreve 客户端（批量最快）", "cloudreve")
        idx = self.upload_backend.findData(str(ctx.config.get("upload_backend", "auto")))
        self.upload_backend.setCurrentIndex(max(0, idx))
        run_layout.addRow("上传模式", self.upload_backend)
        self.mount_root = QLineEdit(str(ctx.config.cloudreve_mount_root))
        self.mount_root.setPlaceholderText(r"例如 F:\NCM\_cloud_mount\小蓝云盘")
        run_layout.addRow("Cloudreve 挂载目录", self.mount_root)
        self.max_upload_mb = QDoubleSpinBox()
        self.max_upload_mb.setRange(0.2, 2048.0)
        self.max_upload_mb.setDecimals(1)
        self.max_upload_mb.setSingleStep(0.1)
        self.max_upload_mb.setValue(float(ctx.config.get("webdav_max_mb", 1.9)))
        run_layout.addRow("WebDAV 单文件安全上限（MB）", self.max_upload_mb)
        self.max_depth = QSpinBox()
        self.max_depth.setRange(1, 10)
        self.max_depth.setValue(int(ctx.config.get("extract_max_depth", 5)))
        run_layout.addRow("压缩包最大嵌套层数", self.max_depth)
        seven_row = QHBoxLayout()
        self.seven_zip = QLineEdit(str(ctx.config.get("seven_zip_path", "")))
        self.seven_zip.setPlaceholderText("留空自动探测 7z.exe")
        seven_row.addWidget(self.seven_zip)
        pick = QPushButton("选择…")
        pick.clicked.connect(self._pick_seven)
        seven_row.addWidget(pick)
        wrap2 = QWidget()
        wrap2.setLayout(seven_row)
        run_layout.addRow("7-Zip 路径", wrap2)
        self.root.addWidget(run_box)

        other_box = QGroupBox("安全与维护")
        other_layout = QVBoxLayout(other_box)
        other_layout.setSpacing(8)
        self.vault_prompt = QCheckBox("启动时询问主密码")
        self.vault_prompt.setToolTip(
            "取消勾选：启动直接进主界面，不再弹解锁窗；密码库保持锁定，"
            "要用压缩包密码库或网盘凭据时去「密码库」页点「解锁」。")
        self.vault_prompt.setChecked(bool(ctx.config.get("vault_prompt_on_startup", True)))
        other_layout.addWidget(self.vault_prompt)
        self.publish_prompt = QCheckBox("云端数据变了就弹窗提醒发布")
        self.publish_prompt.setToolTip(
            "取消勾选：不再弹「云端数据变了」，只在状态栏亮着「目录待更新」按钮，自己想起来点。")
        self.publish_prompt.setChecked(bool(ctx.config.get("publish_prompt", True)))
        other_layout.addWidget(self.publish_prompt)

        backup_row = QHBoxLayout()
        backup_row.addWidget(QLabel("自动备份周期"))
        self.backup_schedule = QComboBox()
        self.backup_schedule.addItem("仅手动", "manual")
        self.backup_schedule.addItem("每天", "daily")
        self.backup_schedule.addItem("每周", "weekly")
        self.backup_schedule.addItem("每月", "monthly")
        _bidx = self.backup_schedule.findData(str(ctx.config.get("backup_schedule", "manual")))
        self.backup_schedule.setCurrentIndex(max(0, _bidx))
        self.backup_schedule.setToolTip("只备份数据库/规则/配置，不含小说正文；正文冷备份在本地 ZIP 归档库")
        backup_row.addWidget(self.backup_schedule)
        backup_row.addStretch(1)
        other_layout.addLayout(backup_row)

        startup_row = QHBoxLayout()
        self.start_with_windows = QCheckBox("开机自动启动")
        self.start_with_windows.setChecked(autostart.is_enabled())
        self.minimize_to_tray = QCheckBox("关闭窗口时收进系统托盘（不退出）")
        self.minimize_to_tray.setChecked(bool(ctx.config.get("minimize_to_tray", True)))
        startup_row.addWidget(self.start_with_windows)
        startup_row.addWidget(self.minimize_to_tray)
        startup_row.addStretch(1)
        other_layout.addLayout(startup_row)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        for col in range(3):
            grid.setColumnStretch(col, 1)

        reconcile_btn = QPushButton("三方对账")
        reconcile_btn.setToolTip(
            "一处看四件事：云端有没有书库里已删/已进回收站的文件、"
            "归档索引有没有多出条目、ZIP 包内有没有孤儿条目、"
            "以及云端文件大小/重复路径是否对得上。读客户端索引，几秒钟")
        reconcile_btn.clicked.connect(self._run_reconcile)
        grid.addWidget(reconcile_btn, 0, 0)
        temp_btn = QPushButton("清理临时文件")
        temp_btn.setToolTip("清掉「查看文件」临时解压目录和归档残留的 .tmp.zip")
        temp_btn.clicked.connect(self._clean_temp_files)
        grid.addWidget(temp_btn, 0, 1)
        clean_btn = QPushButton("清理到期本地副本")
        clean_btn.clicked.connect(self._clean_local)
        grid.addWidget(clean_btn, 0, 2)
        open_pending = QPushButton("查看待删除区")
        open_pending.clicked.connect(lambda: open_folder(self.ctx.config.dir("pending_delete")))
        grid.addWidget(open_pending, 1, 0)
        backup_btn = QPushButton("立即备份软件数据")
        backup_btn.clicked.connect(self._backup)
        grid.addWidget(backup_btn, 1, 1)
        master_btn = QPushButton("修改主密码")
        master_btn.clicked.connect(self._change_master)
        grid.addWidget(master_btn, 1, 2)
        self.restore_prompts_btn = QPushButton("恢复已隐藏的提示")
        self.restore_prompts_btn.setToolTip(
            "被勾过「下次不再显示」的提示（密码库重试结果、无需密码等）会重新出现")
        self.restore_prompts_btn.clicked.connect(self._restore_prompts)
        grid.addWidget(self.restore_prompts_btn, 2, 0)
        other_layout.addLayout(grid)

        save_row = QHBoxLayout()
        save_row.addStretch(1)
        save_btn = QPushButton("保存设置")
        save_btn.setObjectName("primary")
        save_btn.clicked.connect(self._save)
        save_row.addWidget(save_btn)
        other_layout.addLayout(save_row)
        self.root.addWidget(other_box)
        self.root.addStretch(1)

    def _run_reconcile(self) -> None:
        """三方对账：扫云端幽灵 / 索引孤儿 / 包内孤儿，扫完可一键修复。"""
        from ..modules.reconcile import summarize

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("三方对账")
        box.setText(
            "会同时核对：\n"
            "· 云端（网盘）有没有书库里已经删掉/进了回收站、却还留在正式目录的文件；\n"
            "· 归档索引里有没有书库里已经不存在的条目；\n"
            "· ZIP 包内有没有索引里已经没有的孤儿文件。\n\n"
            "只扫归档（索引+包内）几秒钟；连云端一起扫读的是网盘客户端的本地索引，"
            "一般十几秒内出结果，不联网、不下载文件。"
        )
        archive_btn = box.addButton("只扫归档（快）", QMessageBox.AcceptRole)
        full_btn = box.addButton("连云端一起扫", QMessageBox.ActionRole)
        box.addButton("取消", QMessageBox.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is archive_btn:
            full = False
        elif clicked is full_btn:
            full = True
        else:
            return
        if not self.ensure_vault_unlocked("对账要读取网盘凭据。"):
            return

        # 只扫归档时，把云端部分跳过：worker 里 scan(include_cloud=full)
        worker = _ReconcileWorker(self.ctx, "scan", None, include_cloud=full, parent=self)
        dialog = QProgressDialog("开始扫描…", "取消", 0, 0, self)
        dialog.setWindowTitle("三方对账")
        dialog.setWindowModality(Qt.WindowModal)
        dialog.setMinimumDuration(0)
        worker.progress.connect(dialog.setLabelText)
        dialog.canceled.connect(worker.requestInterruption)

        def done(report: dict) -> None:
            dialog.close()
            if report.get("error"):
                QMessageBox.warning(self, "三方对账", report["error"])
                return
            text = summarize(report)
            lines = []
            for key, label in (("cloud_orphan", "云端多出（书库里已没有）"),
                               ("index_orphan", "ZIP 包里多出（书库已删除、包里还在）"),
                               ("package_orphan", "包内孤儿文件")):
                items = (report.get("cloud", {}).get("orphan") or []) if key == "cloud_orphan" else (
                    report.get("index", {}).get("orphan") or [] if key == "index_orphan" else
                    report.get("index", {}).get("package_orphan") or [])
                if items:
                    lines.append(f"\n{label} {len(items)} 条，前 5 条：")
                    for it in items[:5]:
                        label_text = it if isinstance(it, str) else (
                            it.get("title") or it.get("name") or it.get("path") or "")
                        if isinstance(it, dict) and it.get("archive"):
                            label_text = f"{label_text}（{it.get('archive')}）"
                        lines.append(f"· {str(label_text).rsplit('/', 1)[-1]}")
            meta = report.get("meta") or {}
            for mkey, mlabel in (("size_mismatch", "云端大小不符"), ("dup_path", "重复云端路径")):
                mitems = meta.get(mkey) or []
                if mitems:
                    lines.append(f"\n{mlabel} {len(mitems)} 条，前 5 条：")
                    for it in mitems[:5]:
                        mname = (it.get("path") if isinstance(it, dict) else it) or ""
                        lines.append(f"· {str(mname).rsplit('/', 1)[-1]}")
            if report.get("report_path"):
                lines.append(f"\n完整报告：{report['report_path']}")
            c = report.get("counts") or {}
            total = sum(int(c.get(k, 0) or 0) for k in
                        ("cloud_orphan", "cloud_trashed", "index_orphan", "index_missing",
                         "package_orphan", "index_not_in_index", "index_not_in_package"))
            if total:
                ask = QMessageBox(self)
                ask.setIcon(QMessageBox.Question)
                ask.setWindowTitle("三方对账")
                ask.setText(text + "\n".join(lines) + "\n\n现在就收敛这些差异吗？")
                yes = ask.addButton("立即修复", QMessageBox.AcceptRole)
                ask.addButton("先不修", QMessageBox.RejectRole)
                ask.exec()
                if ask.clickedButton() == yes:
                    self._apply_reconcile(report)
                return
            QMessageBox.information(self, "三方对账", text + "\n".join(lines))

        worker.finished_with.connect(done)
        worker.start()
        dialog.exec()

    def _apply_reconcile(self, report: dict) -> None:
        from ..modules.reconcile import summarize

        worker = _ReconcileWorker(self.ctx, "fix", report, self)
        counts = report.get("counts") or {}
        total = sum(int(counts.get(k, 0) or 0) for k in
                    ("cloud_orphan", "cloud_trashed", "index_orphan", "index_missing",
                     "package_orphan"))
        dialog = QProgressDialog(
            f"准备修复，共 {total} 项；云端文件逐个挪，可能要几分钟…", None, 0, 0, self)
        dialog.setWindowTitle("三方对账 · 修复")
        dialog.setWindowModality(Qt.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setCancelButton(None)
        worker.progress.connect(dialog.setLabelText)

        def done(result: dict) -> None:
            dialog.close()
            if result.get("error"):
                QMessageBox.warning(self, "三方对账", result["error"])
                return
            fix = result.get("fix") or {}
            idx = fix.get("index") or {}
            lines = [
                f"云端挪走 {len((fix.get('cloud') or {}).get('done') or [])} 个文件（进 小说书库/_孤儿文件，确认没用可手动删）",
                f"回收站书云端收走 {(fix.get('trashed') or {}).get('moved', 0)} 个",
                f"ZIP 包里剔除 {idx.get('removed', 0)} 本（书库已删的）",
                f"外部账本按包内重建 {idx.get('rebuilt', 0)} 本",
                f"补归档 {idx.get('archived', 0)} 本",
                f"重写归档包 {len((fix.get('package') or {}).get('rewritten') or [])} 个"
            ]
            if idx.get("backup"):
                lines.append(f"旧账本已备份：{idx['backup']}")
            fails = list((fix.get('cloud') or {}).get('failed') or []) + \
                list((fix.get('index') or {}).get('failed') or []) + \
                list((fix.get('package') or {}).get('failed') or []) + \
                list((fix.get('trashed') or {}).get('failed') or [])
            text = "修复完成：\n" + "\n".join(lines)
            if fails:
                text += f"\n\n未完成 {len(fails)} 项（前 3 条）：" + "；".join(f[:120] for f in fails[:3])
            try:
                from ..core.logs import get_logger
                get_logger().info("[reconcile] 修复完成：%s", "；".join(lines))
            except Exception:  # noqa: BLE001
                pass
            QMessageBox.information(self, "三方对账", text)
            if hasattr(self, "refresh"):
                self.refresh()

        worker.finished_with.connect(done)
        worker.start()
        dialog.exec()

    def _restore_prompts(self) -> None:
        count = prompts.reset_all(self.ctx)
        if count:
            QMessageBox.information(self, "已恢复", f"恢复了 {count} 条被隐藏的提示，下次触发时会重新弹出。")
        else:
            QMessageBox.information(self, "没有可恢复的", "现在没有被你勾掉「下次不再显示」的提示。")

    def refresh(self) -> None:
        self.data_root.setText(str(self.ctx.config.data_root))

    def _apply_theme_choice(self) -> None:
        mode = self.theme_combo.currentData() or "system"
        win = self.window()
        if hasattr(win, "apply_theme_mode"):
            win.apply_theme_mode(str(mode))

    def _change_root(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择新的数据根目录", str(self.ctx.config.data_root))
        if not folder:
            return
        if QMessageBox.question(
            self, "迁移数据目录",
            f"将把现有数据迁移到：\n{folder}\n\n迁移前请确认任务已暂停。是否继续？",
        ) != QMessageBox.Yes:
            return
        self.ctx.importer.stop_watching()
        ok, message = self.ctx.config.migrate_data_root(folder)
        QMessageBox.information(self, "迁移结果", message + "（请重启软件以使用新目录）")

    def _pick_seven(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择 7z.exe", "C:/Program Files/7-Zip", "*.exe")
        if path:
            self.seven_zip.setText(path)

    def _pick_dir(self, target: QLineEdit, title: str) -> None:
        folder = QFileDialog.getExistingDirectory(self, title, target.text().strip() or str(self.ctx.config.data_root))
        if folder:
            target.setText(folder)

    def _clean_temp_files(self) -> None:
        view_tmp = self.ctx.config.data_root / "Temp" / "_查看"
        size = 0
        if view_tmp.exists():
            size = sum(p.stat().st_size for p in view_tmp.rglob("*") if p.is_file())
        answer = QMessageBox.question(
            self, "清理临时文件",
            f"将清掉「查看文件」临时解压目录（{size / 1048576:.1f} MB）和归档残留的 .tmp.zip。\n"
            "不影响书库、归档 ZIP 和云盘。是否继续？",
        )
        if answer != QMessageBox.Yes:
            return
        if view_tmp.exists():
            shutil.rmtree(view_tmp, ignore_errors=True)
        removed_archive = self.ctx.archive.cleanup_tmp()
        QMessageBox.information(
            self, "清理完成",
            f"临时查看目录已清；归档残留清理 {removed_archive} 个文件。",
        )

    def _save(self) -> None:
        workers = self.concurrency.value()
        self.ctx.config.update(
            task_concurrency=workers,
            extract_concurrency=workers,
            size_stable_seconds=self.stable_seconds.value(),
            min_free_gb=self.min_free.value(),
            retain_local_days=self.retain_days.value(),
            log_retain_days=self.log_retain_days.value(),
            auto_clean_local=self.auto_clean.isChecked(),
            upload_backend=self.upload_backend.currentData(),
            cloudreve_mount_root=self.mount_root.text().strip(),
            webdav_max_mb=self.max_upload_mb.value(),
            extract_max_depth=self.max_depth.value(),
            seven_zip_path=self.seven_zip.text().strip(),
            export_failed_dir=self.export_failed_dir.text().strip(),
            archive_root=self.archive_root.text().strip(),
            vault_prompt_on_startup=self.vault_prompt.isChecked(),
            publish_prompt=self.publish_prompt.isChecked(),
            backup_schedule=self.backup_schedule.currentData(),
            minimize_to_tray=self.minimize_to_tray.isChecked(),
        )
        if self.start_with_windows.isChecked():
            autostart.enable()
        else:
            autostart.disable()
        self.ctx.config.save()
        running = 0
        try:
            running = self.ctx.task_center.ensure_workers(workers)
        except Exception:  # noqa: BLE001
            from ..core.logs import get_logger

            get_logger().warning("调整任务并发失败", exc_info=True)
        hint = f"当前在跑 {running} 个任务线程" if running else "并发改动重启后生效"
        QMessageBox.information(
            self, "已保存",
            f"设置已保存（{hint}）。并发调小、以及其它部分参数需重启软件生效。",
        )

    def _clean_local(self) -> None:
        candidates = [c for c in self.ctx.cleanup.candidates() if c["due"] and c["cloud_verified"]]
        if not candidates:
            QMessageBox.information(
                self, "清理本地副本",
                "没有可清理的文件。只有「云端已校验通过」且「已过保留期」的本地副本才会被清理。",
            )
            return
        if QMessageBox.question(
            self, "清理本地副本",
            f"将清理 {len(candidates)} 个已上传校验的本地副本（云端仍保留）。是否继续？",
        ) != QMessageBox.Yes:
            return
        removed, failed = 0, 0
        for item in candidates:
            ok, _ = self.ctx.cleanup.clean(item["location_id"])
            removed += 1 if ok else 0
            failed += 0 if ok else 1
        QMessageBox.information(self, "清理完成", f"已清理 {removed} 个，跳过 {failed} 个（原因为校验不通过或已不存在）。")

    def _backup(self) -> None:
        from ..modules.sysbackup import backup_software_data

        ok, message = backup_software_data(self.ctx)
        QMessageBox.information(self, "备份", message) if ok else QMessageBox.warning(self, "备份失败", message)

    def _change_master(self) -> None:
        if self.ctx.vault.mode == "plain":
            new = ask_text(
                self, "启用主密码加密",
                "设置主密码（至少 6 位；设置后下次启动需要解锁）", "",
            )
            if not new:
                return
            try:
                ok = self.ctx.vault.change_master("", new)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "失败", str(exc))
                return
            if ok:
                QMessageBox.information(self, "完成", "已启用主密码加密，密码库内容已重新加密。")
            else:
                QMessageBox.warning(self, "失败", "启用加密失败。")
            return

        old = ask_text(self, "修改主密码", "当前主密码", "")
        if old is None:
            return
        new = ask_text(self, "修改主密码", "新主密码（至少 6 位）", "")
        if not new:
            return
        if self.ctx.vault.change_master(old, new):
            QMessageBox.information(self, "完成", "主密码已更新，密码库内容已重新加密。")
        else:
            QMessageBox.warning(self, "失败", "旧主密码不正确。")


# ================= 网盘账户 =================
class AccountDialog(QDialog):
    def __init__(self, parent=None, account: dict | None = None):
        super().__init__(parent)
        self._original = account
        self.setWindowTitle("编辑网盘账户" if account else "新增网盘账户")
        self.setMinimumWidth(560)
        form = QFormLayout(self)
        self.kind = QComboBox()
        self.kind.addItem("WebDAV 网关", "webdav")
        self.kind.addItem("Cloudreve v4 后端（直传）", "cloudreve")
        self.kind.addItem("S3 兼容（缤纷云）", "s3")
        if account:
            idx = self.kind.findData(account.get("kind"))
            self.kind.setCurrentIndex(idx if idx >= 0 else 0)
        form.addRow("账户类型", self.kind)
        self.name = QLineEdit(account["name"] if account else "")
        form.addRow("账户名称", self.name)
        self.base_url = QLineEdit(account["base_url"] if account else "")
        self._url_label = QLabel("WebDAV 地址")
        form.addRow(self._url_label, self.base_url)
        self._sync_url_hint()
        self.kind.currentIndexChanged.connect(lambda _: self._sync_url_hint())
        extra0 = account.get("extra") or {} if account else {}
        self.bucket = QLineEdit(extra0.get("bucket", ""))
        self.bucket.setPlaceholderText("存储桶名，如 ncm-archive")
        self.region = QLineEdit(extra0.get("region", "cn-east-1"))
        self.region.setPlaceholderText("区域，缤纷云固定 cn-east-1")
        self._bucket_label = QLabel("存储桶")
        self._region_label = QLabel("区域")
        form.addRow(self._bucket_label, self.bucket)
        form.addRow(self._region_label, self.region)
        self.root_path = QLineEdit(account["root_path"] if account else "")
        self.root_path.setPlaceholderText("可留空；如填 books 则只在该子目录下读写")
        form.addRow("子目录（可选）", self.root_path)
        self.username = QLineEdit(account["username"] if account else "")
        form.addRow("用户名", self.username)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText("编辑时留空表示不修改" if account else "应用专用密码")
        self.pw_hint = QLabel("")
        self.pw_hint.setObjectName("hint")
        self.pw_hint.setWordWrap(True)
        self.pw_hint.hide()
        pw_box = QVBoxLayout()
        pw_box.setContentsMargins(0, 0, 0, 0)
        pw_box.addWidget(self.password)
        pw_box.addWidget(self.pw_hint)
        form.addRow("密码 / 应用密码", pw_box)
        self.password.textChanged.connect(self._check_password)
        self.role = QComboBox()
        self.role.addItem("主网盘（正式书库）", "primary")
        self.role.addItem("备份网盘", "backup")
        if account:
            self.role.setCurrentIndex(0 if account["role"] == "primary" else 1)
        form.addRow("角色", self.role)
        hint = QLabel(
            "密码会用主密码派生的密钥加密后存入数据库，不会写入日志；\n"
            "建议使用服务商提供的「应用专用密码」而不是登录密码。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        form.addRow(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _sync_url_hint(self) -> None:
        kind = self.kind.currentData()
        if kind == "cloudreve":
            self._url_label.setText("站点地址")
            self.base_url.setPlaceholderText("例如 https://pan.example.cn（不带 /dav）")
            if getattr(self, "username", None) is not None:
                self.username.setPlaceholderText("登录邮箱")
        elif kind == "s3":
            self._url_label.setText("S3 端点")
            self.base_url.setPlaceholderText("例如 https://s3.bitiful.net")
            if getattr(self, "username", None) is not None:
                self.username.setPlaceholderText("Access Key（AK）")
        else:
            self._url_label.setText("WebDAV 地址")
            self.base_url.setPlaceholderText("例如 https://pan.example.cn/dav")
            if getattr(self, "username", None) is not None:
                self.username.setPlaceholderText("")
        show_s3 = kind == "s3"
        if getattr(self, "bucket", None) is not None:
            self.bucket.setVisible(show_s3)
            self.region.setVisible(show_s3)
            self._bucket_label.setVisible(show_s3)
            self._region_label.setVisible(show_s3)

    def _check_password(self, text: str) -> None:
        """边输边查：长度看得见、混进中文/全角立刻变红，省得存进去再对着 401 猜。"""
        if not text:
            self.pw_hint.hide()
            return
        bad = [i for i, ch in enumerate(text) if ord(ch) > 255]
        if bad:
            self.pw_hint.setText(
                f"已输入 {len(text)} 个字符，第 {index_spans(bad)} 位不是英文字符（中文/全角符号），"
                "WebDAV 登录基本会失败"
            )
            self.pw_hint.setStyleSheet(f"color: {palette()['failed_text']};")
        else:
            self.pw_hint.setText(f"已输入 {len(text)} 个字符，纯英文/数字/符号，正常")
            self.pw_hint.setStyleSheet(f"color: {palette()['ok_text']};")
        self.pw_hint.show()

    def _accept(self) -> None:
        if not self.name.text().strip():
            QMessageBox.warning(self, "提示", "账户名称不能为空。")
            return
        if not self.base_url.text().strip().startswith(("http://", "https://")):
            QMessageBox.warning(self, "提示", "地址必须以 http:// 或 https:// 开头。")
            return
        if self.kind.currentData() == "s3" and not self.bucket.text().strip():
            QMessageBox.warning(self, "提示", "S3 账户需要填写存储桶名（bucket）。")
            return
        orig = self._original
        new_kind = self.kind.currentData()
        kind_changed = orig is not None and orig.get("kind") != new_kind
        if kind_changed:
            if not self.password.text().strip():
                QMessageBox.warning(
                    self, "需要重新填写凭据",
                    f"切换到「{ACCOUNT_KINDS.get(new_kind, new_kind)}」需要重新填写新后端的登录密码，"
                    "不能沿用原账户密码。",
                )
                return
            if QMessageBox.question(self, "切换后端确认", self._switch_preview()) != QMessageBox.Yes:
                return
        warn = _charset_warning(self.values())
        if warn and QMessageBox.question(
            self, "密码里有非英文字符", f"{warn}\n\n仍要按现在的内容保存吗？"
        ) != QMessageBox.Yes:
            return
        self.accept()

    def _switch_preview(self) -> str:
        """跨后端切换前的对照预览：原/新后端、地址、账号、凭据要求与影响、回滚说明。"""
        orig = self._original or {}
        new_kind = self.kind.currentData()
        old_kind = orig.get("kind", "")
        label = lambda k: ACCOUNT_KINDS.get(k, k)
        new_url = normalize_base_url(new_kind, self.base_url.text())
        return "\n".join([
            "即将切换账户后端，保存前请确认：",
            "",
            f"后端：{label(old_kind)}  →  {label(new_kind)}",
            f"地址：{orig.get('base_url', '')}  →  {new_url}",
            f"账号：{orig.get('username', '')}  →  {self.username.text().strip()}",
            "凭据：需要重新填写新后端的登录密码（不能沿用原密码）。",
            "",
            "影响说明：",
            "· 切换后新上传走新后端；既有上传台账（FileLocation）、已上传的云端文件和本地挂载目录"
            "都不会被修改或删除，也不会触发批量重新上传。",
            "· 保存前会自动生成当前账户配置快照；若切换失败，可通过快照一键恢复原配置"
            "（含原密码密文，无需重新输入旧密码）。",
            "",
            "确认按以上变更保存吗？",
        ])

    def values(self) -> dict:
        kind = self.kind.currentData()
        values = {
            "name": self.name.text().strip(),
            "kind": kind,
            "base_url": normalize_base_url(kind, self.base_url.text()),
            "root_path": self.root_path.text().strip(),
            "username": self.username.text().strip(),
            "password": self.password.text(),
            "role": self.role.currentData(),
        }
        if kind == "s3":
            values["extra"] = {
                "bucket": self.bucket.text().strip(),
                "region": self.region.text().strip() or "cn-east-1",
            }
        return values


def _charset_warning(values: dict) -> str:
    """账号/密码里混了中文或全角字符时先说清楚，别等到点测试才报编码错误。"""
    for label in ("用户名", "密码"):
        value = values.get("username" if label == "用户名" else "password") or ""
        bad = [i for i, ch in enumerate(value) if ord(ch) > 255]
        if bad:
            return (
                f"{label}里有 {len(bad)} 个非英文字符（第 {index_spans(bad)} 位），"
                "通常是粘贴时混进了中文、全角符号或全角空格。\n"
                "WebDAV 登录只稳妥支持英文/数字，这样的密码基本会登录失败 —— 建议删掉重敲。"
            )
    return ""


class _IntroReviewDialog(QDialog):
    """简介重刷对照表：勾选要覆盖的书；不可覆盖的行禁用勾选。"""

    COL_CHECK, COL_TITLE, COL_OLD, COL_NEW, COL_STATUS = range(5)
    STATUS_TEXT = {
        "changed": "可覆盖",
        "same": "无变化",
        "empty": "取不到文件",
        "still_ad": "重抽仍带广告",
    }

    def __init__(self, parent, samples: list[dict]):
        super().__init__(parent)
        self._rows = samples
        self.setWindowTitle("重刷简介 · 选择覆盖")
        self.resize(960, 560)

        root = QVBoxLayout(self)
        top = QHBoxLayout()
        self._label = QLabel("")
        top.addWidget(self._label, 1)
        self._all_btn = QPushButton("全选")
        self._none_btn = QPushButton("全不选")
        self._all_btn.clicked.connect(lambda: self._set_all(True))
        self._none_btn.clicked.connect(lambda: self._set_all(False))
        top.addWidget(self._all_btn)
        top.addWidget(self._none_btn)
        root.addLayout(top)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["覆盖", "书名", "原简介", "新简介", "状态"])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setFocusPolicy(Qt.NoFocus)
        for index, width in enumerate([50, 180, 320, 320, 110]):
            self.table.setColumnWidth(index, width)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.cellClicked.connect(self._on_cell_clicked)
        root.addWidget(self.table, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("确认覆盖")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._checks: list[BoxTick | None] = []
        self._fill()

    def _on_cell_clicked(self, row: int, col: int) -> None:
        """点「覆盖」格任意位置就切换勾选，不必对准小方框。"""
        if col != self.COL_CHECK:
            return
        tick = self._checks[row] if row < len(self._checks) else None
        if tick is None or not tick.isEnabled():
            return
        tick.setChecked(not tick.isChecked())

    def _fill(self) -> None:
        self.table.setRowCount(len(self._rows))
        self._checks = []
        for index, row in enumerate(self._rows):
            status = row.get("status", "empty")
            usable = status == "changed"
            tick = BoxTick(size=22)
            tick.setEnabled(usable)
            tick.setChecked(usable)
            tick.toggled.connect(lambda *_: self._sync_label())
            self.table.setCellWidget(index, self.COL_CHECK, tick)
            self.table.setItem(index, self.COL_CHECK, QTableWidgetItem(""))
            self._checks.append(tick)

            self._set_text(index, self.COL_TITLE, row.get("title", "") or "")
            self._set_text(index, self.COL_OLD, (row.get("old") or "").strip() or "（空）")
            self._set_text(index, self.COL_NEW, (row.get("new") or "").strip() or "（取不到文件）")
            self._set_text(index, self.COL_STATUS, self.STATUS_TEXT.get(status, status),
                           muted=not usable)
        self.table.resizeRowsToContents()
        self._sync_label()

    def _set_text(self, row: int, col: int, text: str, muted: bool = False) -> None:
        item = QTableWidgetItem(text)
        item.setToolTip(text)
        if muted:
            item.setForeground(QColor(palette()["muted2"]))
        self.table.setItem(row, col, item)

    def _set_all(self, checked: bool) -> None:
        for index, row in enumerate(self._rows):
            if row.get("status") != "changed":
                continue
            self._checks[index].setChecked(checked)
        self._sync_label()

    def _sync_label(self) -> None:
        self._label.setText(
            f"候选 {len(self._rows)} 本，当前勾选 {len(self.selected_ids())} 本（仅「可覆盖」行可勾选）。")

    def selected_ids(self) -> list[str]:
        ids = []
        for index, row in enumerate(self._rows):
            tick = self._checks[index] if index < len(self._checks) else None
            if tick is not None and tick.isChecked():
                ids.append(row["book_id"])
        return ids


class _BodyReviewDialog(QDialog):
    """正文清洗复核工作台：逐本对照原/清洗后，勾选采纳或保留。

    表格自带滚动条、对话框可拖拽缩放；被删内容样例放 tooltip，超长不撑破行高。
    """

    COL_CHECK, COL_TITLE, COL_AUTHOR, COL_CHARS, COL_KEEP, COL_CHAPTERS, COL_REMOVED, COL_DROPPED = range(8)

    def __init__(self, parent, samples: list[dict]):
        super().__init__(parent)
        self._rows = samples
        self.setWindowTitle("正文清洗复核 · 对照预览")
        self.resize(1040, 600)

        root = QVBoxLayout(self)
        top = QHBoxLayout()
        self._label = QLabel("")
        top.addWidget(self._label, 1)
        self._review_btn = QPushButton("复核选中疑点")
        self._review_btn.clicked.connect(self._open_issue_review)
        top.addWidget(self._review_btn)
        self._all_btn = QPushButton("全选")
        self._none_btn = QPushButton("全不选")
        self._all_btn.clicked.connect(lambda: self._set_all(True))
        self._none_btn.clicked.connect(lambda: self._set_all(False))
        top.addWidget(self._all_btn)
        top.addWidget(self._none_btn)
        root.addLayout(top)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["采纳", "书名", "作者", "字数 原→清", "留存", "章节 原→清", "删行/片段", "被删内容样例"])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setFocusPolicy(Qt.NoFocus)
        for index, width in enumerate([50, 200, 120, 150, 80, 110, 100, 320]):
            self.table.setColumnWidth(index, width)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.cellClicked.connect(self._on_cell_clicked)
        self.table.horizontalHeader().setSectionResizeMode(
            self.COL_TITLE, QHeaderView.Stretch)
        root.addWidget(self.table, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("按勾选写回正本")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._checks: list[BoxTick | None] = []
        self._decisions: dict[str, dict] = {}
        self._fill()

    def _on_cell_clicked(self, row: int, col: int) -> None:
        if col != self.COL_CHECK:
            return
        tick = self._checks[row] if row < len(self._checks) else None
        if tick is None or not tick.isEnabled():
            return
        tick.setChecked(not tick.isChecked())

    def _open_issue_review(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            QMessageBox.information(self, "复核疑点", "先在列表里选中一本书。")
            return
        sample = self._rows[row]
        if sample.get("status") not in ("changed", "clean"):
            QMessageBox.information(self, "复核疑点", "这本未取到正文，无法复核疑点。")
            return
        dlg = _IssueReviewDialog(self, sample)
        if dlg.exec():
            self._decisions[sample["book_id"]] = dlg.decisions()
            item = self.table.item(row, self.COL_TITLE)
            if item and "●" not in item.text():
                item.setText(item.text() + " ●已裁")

    def _fill(self) -> None:
        self.table.setRowCount(len(self._rows))
        self._checks = []
        for index, row in enumerate(self._rows):
            status = row.get("status", "empty")
            usable = status in ("changed", "clean")
            tick = BoxTick(size=22)
            tick.setEnabled(usable)
            tick.setChecked(usable)
            tick.toggled.connect(lambda *_: self._sync_label())
            self.table.setCellWidget(index, self.COL_CHECK, tick)
            self._checks.append(tick)

            title = row.get("title", "") or ""
            if not usable:
                title += " （缺源，未取到正文）"
            self._set_text(index, self.COL_TITLE, title, muted=not usable)
            self._set_text(index, self.COL_AUTHOR, row.get("author", "") or "", muted=not usable)
            self._set_text(index, self.COL_CHARS,
                           f"{row.get('orig_chars', 0)} → {row.get('clean_chars', 0)}"
                           if usable else "—", muted=not usable)
            self._set_text(index, self.COL_KEEP,
                           f"{row.get('keep_ratio', 0):.0%}" if usable else "—", muted=not usable)
            self._set_text(index, self.COL_CHAPTERS,
                           f"{row.get('orig_chapters', 0)} → {row.get('clean_chapters', 0)}"
                           if usable else "—", muted=not usable)
            self._set_text(index, self.COL_REMOVED,
                           f"行 {row.get('removed', 0)} / 段 {row.get('spans', 0)}"
                           if usable else "—", muted=not usable)
            dropped = " ｜ ".join(row.get("dropped") or [])
            self._set_text(index, self.COL_DROPPED, dropped[:200], muted=True)
        self.table.resizeRowsToContents()
        self._sync_label()

    def _set_text(self, row: int, col: int, text: str, muted: bool = False) -> None:
        item = QTableWidgetItem(text)
        item.setToolTip(text)
        if muted:
            item.setForeground(QColor(palette()["muted2"]))
        self.table.setItem(row, col, item)

    def _set_all(self, checked: bool) -> None:
        for tick in self._checks:
            if tick is not None and tick.isEnabled():
                tick.setChecked(checked)
        self._sync_label()

    def _sync_label(self) -> None:
        self._label.setText(
            f"候选 {len(self._rows)} 本，当前勾选 {len(self.selected_ids())} 本（勾选=采纳规则清洗）。")

    def selected_ids(self) -> list[str]:
        return [self._rows[i]["book_id"] for i, t in enumerate(self._checks) if t and t.isChecked()]

    def review_decisions(self) -> dict[str, dict]:
        """已人工裁决的逐本裁决表：{book_id: {行号: 裁决}}。"""
        return dict(self._decisions)


class _IssueReviewDialog(QDialog):
    """单本疑点片段复核：逐条 保留 / 删除 / 修改。

    上下文整段可见，命中短句由规则定位；夹心广告只圈命中片段，同段正文保留。
    裁决结果经 :meth:`decisions` 回传给第一级对话框。
    """

    COL_LINE, COL_RULE, COL_CONF, COL_CONTEXT, COL_VERDICT, COL_EDIT = range(6)

    def __init__(self, parent, sample: dict):
        super().__init__(parent)
        self._sample = sample
        self.setWindowTitle(f"疑点复核 · {sample.get('title', '')}")
        self.resize(1000, 560)

        root = QVBoxLayout(self)
        issues = sample.get("issues") or []
        root.addWidget(QLabel(
            f"共 {len(issues)} 条疑点：营销/联系方式/落款类默认「删除」，站点菜单/词库附加默认「保留」；可逐条改判，要改字句选「修改」并填改后文本。"))

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["行号", "规则", "置信度", "上下文 / 命中行", "裁决", "改后文本"])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setFocusPolicy(Qt.NoFocus)
        for index, width in enumerate([60, 90, 70, 320, 100, 260]):
            self.table.setColumnWidth(index, width)
        self.table.verticalHeader().setDefaultSectionSize(30)
        root.addWidget(self.table, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("保存裁决")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._edits: list[QLineEdit] = []
        self._verdicts: list[QComboBox] = []
        self._fill(issues)

    def _fill(self, issues: list[dict]) -> None:
        self.table.setRowCount(len(issues))
        self._edits, self._verdicts = [], []
        for index, iss in enumerate(issues):
            self._set_item(index, self.COL_LINE, str(iss["line_no"]))
            self._set_item(index, self.COL_RULE, iss["rule"])
            self._set_item(index, self.COL_CONF, iss["confidence"])
            self._set_item(index, self.COL_CONTEXT, iss.get("context") or iss["line"])

            combo = QComboBox()
            combo.addItems(["保留", "删除", "修改"])
            # 按规则分级默认裁决：营销/联系方式/落款类默认删除，其余默认保留。
            if iss.get("rule") in DEFAULT_DROP_RULES:
                combo.setCurrentIndex(1)
            combo.currentIndexChanged.connect(self._on_verdict_changed)
            self.table.setCellWidget(index, self.COL_VERDICT, combo)
            self._verdicts.append(combo)

            edit = QLineEdit()
            edit.setPlaceholderText("选「修改」时填改后文本")
            edit.setEnabled(False)
            self.table.setCellWidget(index, self.COL_EDIT, edit)
            self._edits.append(edit)

    def _on_verdict_changed(self) -> None:
        for combo, edit in zip(self._verdicts, self._edits):
            edit.setEnabled(combo.currentIndex() == 2)

    def _set_item(self, row: int, col: int, text: str) -> None:
        item = QTableWidgetItem(text)
        item.setToolTip(text)
        self.table.setItem(row, col, item)

    def decisions(self) -> dict:
        """返回 {行号(1-based): "drop"|"keep"|{"edit": 文本}}。"""
        out: dict = {}
        issues = self._sample.get("issues") or []
        for iss, combo, edit in zip(issues, self._verdicts, self._edits):
            choice = combo.currentIndex()
            if choice == 1:
                out[iss["line_no"]] = "drop"
            elif choice == 2:
                out[iss["line_no"]] = {"edit": edit.text().strip()}
            else:
                out[iss["line_no"]] = "keep"
        return out


class _BulkDeliveryWorker(QThread):
    """整库投递的三步（建树 / 复制进挂载盘 / 云端回填）都在后台跑。"""

    finished_with = Signal(bool, str, object)
    progress = Signal(int, int, str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            result = self._fn(self.progress.emit)
        except Exception as exc:  # noqa: BLE001
            self.finished_with.emit(False, f"{type(exc).__name__}：{exc}", {})
            return
        self.finished_with.emit(True, "", result or {})


class _TrashCloudWorker(QThread):
    """批量整理后，把刚进回收站的书云端文件后台收进 _回收站 目录。"""

    finished_with = Signal(dict)

    def __init__(self, ctx, book_ids: list[str], parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.book_ids = list(book_ids)

    def run(self) -> None:
        try:
            got = self.ctx.reconcile.sync_trashed(self.book_ids)
        except Exception as exc:  # noqa: BLE001
            got = {"moved": [], "failed": [f"{type(exc).__name__}：{exc}"],
                   "index_removed": 0}
        self.finished_with.emit(got)


def _launch_trash_cloud_recycle(page, book_ids) -> None:
    """后台把刚进回收站的书云端文件软回收进网盘 _回收站；不阻塞界面、不产生上传下载流量。"""
    book_ids = [str(b) for b in (book_ids or []) if b]
    if not book_ids:
        return
    workers = getattr(page, "_trash_cloud_workers", None)
    if workers is None:
        workers = page._trash_cloud_workers = []
    worker = _TrashCloudWorker(page.ctx, book_ids, page)

    def _done(got):
        moved = len(got.get("moved") or [])
        failed = got.get("failed") or []
        page.ctx.logger.info("回收站云端隔离：收走 %s 个，失败 %s 个", moved, len(failed))
        for item in failed[:5]:
            page.ctx.logger.warning("回收站云端隔离失败：%s", item)

    worker.finished_with.connect(_done)
    workers.append(worker)
    worker.start()


class _ReconcileWorker(QThread):
    """三方对账：mode=scan 只读扫描；mode=fix 按上一次报告收敛。"""

    progress = Signal(str)
    finished_with = Signal(dict)

    def __init__(self, ctx, mode: str, report: dict | None = None,
                 include_cloud: bool = True, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.mode = mode
        self.report = report or {}
        self.include_cloud = include_cloud

    def run(self) -> None:
        try:
            if self.mode == "scan":
                got = self.ctx.reconcile.scan(
                    include_cloud=self.include_cloud,
                    progress=self.progress.emit,
                    should_stop=lambda: self.isInterruptionRequested())
                got["report_path"] = self.ctx.reconcile.write_report(got)
            else:
                got = {"fix": self.ctx.reconcile.fix(
                    self.report, cloud_mode="move", progress=self.progress.emit),
                    "report_path": self.report.get("report_path", "")}
        except Exception as exc:  # noqa: BLE001
            got = {"error": f"{type(exc).__name__}：{exc}"}
        self.finished_with.emit(got)


class _DupScanWorker(QThread):
    """后台逐组读文件头判同书；一组的读取失败不牵连整批。"""

    progress = Signal(str)
    finished_with = Signal(list)

    def __init__(self, ctx, groups: list[tuple[str, list[str]]], parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.groups = groups

    def run(self) -> None:
        from ..modules.dup_scan import DupScanner

        scanner = DupScanner(self.ctx)
        results = []
        for index, (group_id, book_ids) in enumerate(self.groups, 1):
            self.progress.emit(f"判同书 {index}/{len(self.groups)}（{len(book_ids)} 本候选）")
            try:
                result = scanner.scan_group(book_ids)
            except Exception as exc:  # noqa: BLE001
                result = {"overall": "unsure", "pairs": [], "fingerprints": {},
                          "error": f"{type(exc).__name__}：{exc}"}
            result["group_id"] = group_id
            results.append(result)
        self.finished_with.emit(results)


class BulkDeliveryDialog(QDialog):
    """整库大批量投递：硬链接目录树 → 客户端队列 → 云端回填。

    这是上次 2 万本手工传法的内置版：
    应用只负责把文件摆成云端的 A-Z 结构并复制进挂载盘，
    真正上传交给小蓝云盘客户端自己的队列（比逐本任务快一个数量级）。
    """

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.worker: _BulkDeliveryWorker | None = None
        self.root = Path(ctx.config.get("bulk_delivery_root") or (ctx.config.data_root / "UploadReady"))
        self.mount = Path(ctx.config.get("cloudreve_mount_root")
                          or (ctx.config.data_root.parent / "_cloud_mount" / "小蓝云盘"))

        self.setWindowTitle("大批量投递（整库直传客户端队列）")
        self.resize(760, 560)
        root = QVBoxLayout(self)

        tip = QLabel(
            "把整库按「小说书库/已完结|未完结|完结未知/A-Z」做成硬链接目录树，"
            "再用 robocopy 多线程复制进小蓝云盘客户端的挂载目录，让客户端自己排队上传。\n"
            "应用不逐本发任务、不逐本查云端，2 万本这种量级靠这个才快。三步可以分开做，重复点也安全。"
        )
        tip.setWordWrap(True)
        root.addWidget(tip)

        cats = QHBoxLayout()
        cats.addWidget(QLabel("投递范围："))
        self.cat_boxes: dict[str, QCheckBox] = {}
        for key, label in (("已完结", "已完结"), ("未完结", "未完结"), ("未知", "完结未知")):
            box = QCheckBox(label)
            box.setChecked(True)
            self.cat_boxes[key] = box
            cats.addWidget(box)
        cats.addStretch(1)
        root.addLayout(cats)

        self.plan_label = QLabel("…")
        self.plan_label.setWordWrap(True)
        root.addWidget(self.plan_label)

        self.path_label = QLabel()
        self.path_label.setWordWrap(True)
        self.path_label.setObjectName("hintLabel")
        root.addWidget(self.path_label)

        buttons = QHBoxLayout()
        self.build_btn = QPushButton("① 生成目录树")
        self.build_btn.clicked.connect(self._build)
        buttons.addWidget(self.build_btn)
        self.deliver_btn = QPushButton("② 复制进挂载盘")
        self.deliver_btn.setObjectName("primary")
        self.deliver_btn.clicked.connect(self._deliver)
        buttons.addWidget(self.deliver_btn)
        self.reconcile_btn = QPushButton("③ 扫描云端并回填")
        self.reconcile_btn.clicked.connect(self._reconcile)
        buttons.addWidget(self.reconcile_btn)
        buttons.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.reject)
        buttons.addWidget(close_btn)
        root.addLayout(buttons)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        root.addWidget(self.bar)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(260)
        root.addWidget(self.log, 1)

        self._refresh_plan()

    # ---------- 小工具 ----------
    def _write(self, text: str) -> None:
        self.log.appendPlainText(text)

    def _selected_categories(self) -> list[str]:
        return [key for key, box in self.cat_boxes.items() if box.isChecked()]

    def _refresh_plan(self) -> None:
        cats = self._selected_categories()
        plan = self.ctx.bulk_delivery.plan(
            [Completion.FINISHED if c == "已完结" else Completion.UNFINISHED if c == "未完结"
             else Completion.UNKNOWN for c in cats]
        )
        per = plan["per_category"]
        detail = "、".join(
            f"{label} {per.get(key, 0)}" for key, label in
            ((Completion.FINISHED, "已完结"), (Completion.UNFINISHED, "未完结"),
             (Completion.UNKNOWN, "完结未知")) if per.get(key)
        ) or "无"
        self.plan_label.setText(
            f"待投递 {plan['count']:,} 本 / {human_size(plan['bytes'])}（{detail}）；"
            f"已跳过云端已校验的文件。\n"
            f"另跳过：待整理没定版 {plan.get('skipped_undecided', 0):,} 个、"
            f"本地已归档/回收站 {plan.get('skipped_gone', 0):,} 个（源文件已不在盘上）。"
        )
        self.path_label.setText(
            f"暂存目录：{self.root}\n客户端挂载目录：{self.mount}"
        )

    def _run(self, fn, note: str) -> None:
        if self.worker is not None and self.worker.isRunning():
            QMessageBox.information(self, "正在执行", "上一件事还没跑完，先等它结束。")
            return
        self.bar.setValue(0)
        self._write(f"— {note} —")
        for btn in (self.build_btn, self.deliver_btn, self.reconcile_btn):
            btn.setEnabled(False)
        self.worker = _BulkDeliveryWorker(fn, self)
        self.worker.progress.connect(self._on_progress)
        self.worker.finished_with.connect(self._on_done)
        self.worker.start()

    def _on_progress(self, done: int, total: int, message: str) -> None:
        if total:
            self.bar.setRange(0, total)
            self.bar.setValue(min(done, total))
        self.bar.setFormat(message + "  %v/%m" if total else message)
        self._write(message)

    def _on_done(self, ok: bool, message: str, result: dict) -> None:
        for btn in (self.build_btn, self.deliver_btn, self.reconcile_btn):
            btn.setEnabled(True)
        self.bar.setFormat("完成" if ok else "失败")
        if not ok:
            self._write(f"失败：{message}")
            QMessageBox.warning(self, "大批量投递", message)
            return
        self._write(str(result))
        reconcile = result.get("reconcile") if isinstance(result, dict) else None
        pruned = (reconcile or {}).get("pruned") if isinstance(reconcile, dict) else result.get("pruned")
        if isinstance(pruned, int) and pruned:
            self._write(f"🧹 已清理中转暂存副本 {pruned} 个，UploadReady 不留残留。")
        if isinstance(result.get("conflict"), int) and result["conflict"]:
            self._write(
                f"⚠ 有 {result['conflict']} 本因为云端路径已被另一条书记录占用而跳过，"
                "已记入「待确认」，先在待确认里合并/改书名再重投。"
            )
        # 回填命中率不到 95% 说明客户端还没传完：在弹窗里也要说，别只写日志
        manifest = result.get("manifest")
        matched = result.get("matched")
        if isinstance(manifest, int) and isinstance(matched, int) and manifest:
            ratio = matched / manifest
            if ratio < 0.95:
                self._write(
                    f"⚠ 只回填了 {matched}/{manifest}（{ratio:.1%}）：客户端还没传完，"
                    "等队列空了再点一次「③ 扫描云端并回填」。"
                )
                QMessageBox.warning(
                    self, "回填不完整",
                    f"云端只命中 {matched}/{manifest} 个（{ratio:.1%}）。\n"
                    "客户端队列还没传完，等它空了再点一次「③ 扫描云端并回填」；\n"
                    "底栏「待上传文件」会保留没回填的那部分，不会误标成已上传。",
                )
        self._refresh_plan()

    # ---------- 三步 ----------
    def _build(self) -> None:
        cats = self._selected_categories()
        if not cats:
            QMessageBox.information(self, "大批量投递", "至少勾一个分类。")
            return
        keys = [Completion.FINISHED if c == "已完结" else Completion.UNFINISHED if c == "未完结"
                else Completion.UNKNOWN for c in cats]
        self._run(
            lambda progress: self._do_build(self.root, keys, progress),
            "生成硬链接目录树（不复制正文、不占额外空间）",
        )

    def _do_build(self, root: Path, keys: list[str], progress) -> dict:
        rows = self.ctx.bulk_delivery.rows(keys)
        if not rows:
            return {"count": 0, "linked": 0, "copied": 0, "missing": 0,
                    "manifest": "", "tree": "", "message": "没有需要投递的文件"}
        result = self.ctx.bulk_delivery.build_tree(root, keys, rows=rows, progress=progress)
        self.ctx.config.set("bulk_delivery_root", str(root))
        self.ctx.config.save()
        return {k: v for k, v in result.items() if k != "entries"}

    def _deliver(self) -> None:
        cats = self._selected_categories()
        keys = [Completion.FINISHED if c == "已完结" else Completion.UNFINISHED if c == "未完结"
                else Completion.UNKNOWN for c in cats]
        self._run(
            lambda progress: self.ctx.bulk_delivery.deliver(
                self.root, self.mount, keys, progress=lambda *a: progress(0, 0, a[-1] if a else ""),
            ),
            f"robocopy 复制进挂载盘 {self.mount}（8 线程）",
        )

    def _reconcile(self) -> None:
        # 客户端上传有延迟，一次性扫常常命中很少：按钮也走「带重试」，
        # 连续两轮命中不再增长才停，别让「云端有、库里没台账」的中间态留给人。
        self._run(
            lambda progress: self.ctx.bulk_delivery.reconcile_with_retry(
                self.root, progress=lambda done, total, msg: progress(done, total, msg),
            ),
            "用 WebDAV 只读扫描云端目录，把对得上大小的文件登记为已校验（最多 3 轮，30 秒一轮）",
        )


class _AccountProbeWorker(QThread):
    """在后台线程跑真实上传探针：以前在界面线程里同步跑，服务端不回就整窗卡死。"""

    finished_with = Signal(object)
    progress = Signal(str)

    def __init__(self, accounts, account_id: int, parent=None):
        super().__init__(parent)
        self.accounts = accounts
        self.account_id = account_id

    def run(self) -> None:
        try:
            result = self.accounts.test(self.account_id, progress=self.progress.emit)
        except Exception as exc:  # noqa: BLE001
            result = {"ok": False, "message": f"测试异常：{type(exc).__name__}：{exc}", "report": {}}
        self.finished_with.emit(result)


class _ReclassifyCloudWorker(QThread):
    """后台批量云端归类：服务端 MOVE，不下载正文，避免界面线程卡住。"""

    progress = Signal(int, int)
    finished_with = Signal(object)

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._stop = False

    def request_stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        try:
            result = self.ctx.upload.reclassify_cloud(
                progress=lambda i, t: self.progress.emit(i, t),
                should_stop=lambda: self._stop,
            )
        except Exception as exc:  # noqa: BLE001
            result = {"moved": [], "skipped": 0, "failed": [f"归类异常：{exc}"], "total": 0}
        self.finished_with.emit(result)


class _ReviewUnfinishedWorker(QThread):
    """后台复核未完成/待核验上传：只读核查远端，same_size 再哈希核验补登记，不重传。"""

    progress = Signal(int, int)
    finished_with = Signal(object)

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._stop = False

    def request_stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        try:
            result = self.ctx.upload.review_unfinished_uploads(
                progress=lambda i, t: self.progress.emit(i, t),
                should_stop=lambda: self._stop,
            )
        except Exception as exc:  # noqa: BLE001
            result = {"total": 0, "by_conclusion": {},
                      "details": [], "error": f"{type(exc).__name__}: {exc}"}
        self.finished_with.emit(result)


class _CompletionSyncWorker(QThread):
    """改完结状态后自动串联：本地改库 → 云端归类（仅本次书）→ 归档条目全量刷新。

    三步都在后台线程跑，阶段与进度通过信号回灌界面；取消只在阶段间隙与
    各服务的 should_stop 检查点生效，已写入库的结果不会回滚。
    """

    stage = Signal(str, str)
    progress = Signal(int, int)
    finished_with = Signal(bool, str, object)

    def __init__(self, ctx, book_ids: list[str], completion: str, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.book_ids = list(book_ids)
        self.completion = completion
        self._stop = False

    def request_stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        result: dict = {"done": 0, "failed": 0, "reclassify": None, "archive": None}
        try:
            # 第一步：本地改库
            self.stage.emit("改本地完结状态", f"共 {len(self.book_ids)} 本")
            total = len(self.book_ids)
            for index, book_id in enumerate(self.book_ids, 1):
                if self._stop:
                    break
                try:
                    if self.ctx.library.set_completion(book_id, self.completion):
                        result["done"] += 1
                    else:
                        result["failed"] += 1
                except Exception:  # noqa: BLE001
                    result["failed"] += 1
                self.progress.emit(index, total)
            if self._stop:
                self.finished_with.emit(True, "已取消", result)
                return

            # 第二步：云端归类（只处理本次改的书；服务端 MOVE，不下载正文）
            self.stage.emit("云端归类", "把已上云的副本按新完结状态归位")
            try:
                result["reclassify"] = self.ctx.upload.reclassify_cloud(
                    book_ids=self.book_ids,
                    progress=lambda i, t: self.progress.emit(i, t),
                    should_stop=lambda: self._stop,
                )
            except Exception as exc:  # noqa: BLE001
                result["reclassify"] = {
                    "moved": [], "skipped": 0,
                    "failed": [f"归类异常：{exc}"], "total": 0, "unchanged": 0,
                }

            # 第三步：归档条目全量刷新（归档服务不支持按书过滤，只能整库核对）
            self.stage.emit("归档条目刷新", "核对归档包内条目与当前库元数据")
            try:
                result["archive"] = self.ctx.archive.refresh_entries(
                    progress=lambda i, t: (
                        self.progress.emit(int(i), 100),
                        self.stage.emit("归档条目刷新", str(t)),
                    ),
                    dry_run=False,
                )
            except Exception as exc:  # noqa: BLE001
                result["archive"] = {"error": f"归档刷新异常：{exc}", "replaced": 0,
                                    "changed": 0, "total": 0}

            self.finished_with.emit(True, "", result)
        except Exception as exc:  # noqa: BLE001
            self.finished_with.emit(False, f"{type(exc).__name__}：{exc}", result)


class AccountsPage(BasePage):
    def __init__(self, ctx):
        super().__init__(ctx)
        header = QHBoxLayout()
        title = QLabel("网盘账户")
        title.setObjectName("title")
        header.addWidget(title)
        header.addStretch(1)
        self.root.addLayout(header)

        hint = QLabel(
            "主网盘是正式书库，本地只做临时中转。上传前会先查云端同名文件，默认不覆盖；"
            "连接测试会实测建目录、上传、回读校验、Range、移动、删除，不会只凭“登录成功”就报可用。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.root.addWidget(hint)

        self.table = make_table(
            ["名称", "角色", "地址", "用户名", "保存密码", "实测上行", "单文件上限", "最近测试"],
            [130, 70, 230, 150, 70, 78, 78, 120],
        )
        self.root.addWidget(self.table)

        buttons = QHBoxLayout()
        add_btn = QPushButton("新增账户")
        add_btn.setObjectName("primary")
        add_btn.clicked.connect(self._add)
        buttons.addWidget(add_btn)
        edit_btn = QPushButton("编辑")
        edit_btn.clicked.connect(self._edit)
        buttons.addWidget(edit_btn)
        del_btn = QPushButton("删除")
        del_btn.setObjectName("danger")
        del_btn.clicked.connect(self._delete)
        buttons.addWidget(del_btn)
        self.test_btn = QPushButton("连接测试（真实上传探针）")
        self.test_btn.clicked.connect(self._test)
        buttons.addWidget(self.test_btn)
        browse_btn = QPushButton("浏览云端目录")
        browse_btn.clicked.connect(self._browse)
        buttons.addWidget(browse_btn)
        upload_btn = QPushButton("上传全部待上传")
        upload_btn.clicked.connect(self._upload_all)
        buttons.addWidget(upload_btn)
        self.review_btn = QPushButton("复核待核验上传")
        self.review_btn.setToolTip(
            "核查还在待核验/结果未知的上传：只读核对远端，远端存在且大小一致的继续做"
            "SHA256 核验后补登记；不会重传、不覆盖、不删除云端文件。"
        )
        self.review_btn.clicked.connect(self._review_unfinished)
        buttons.addWidget(self.review_btn)
        self.reclassify_btn = QPushButton("云端重新归类")
        self.reclassify_btn.setToolTip(
            "把已上云的书按本地当前完结状态/书名重新归到正确目录；服务端移动、不下载正文，"
            "已经在正确目录的会自动跳过。"
        )
        self.reclassify_btn.clicked.connect(self._reclassify_cloud)
        buttons.addWidget(self.reclassify_btn)
        backup_sync_btn = QPushButton("同步备份盘")
        backup_sync_btn.setToolTip(
            "把主盘已校验的正本补缺到备份网盘；只补缺、不重传已有副本，本地已清理的会从主盘回源再传。"
        )
        backup_sync_btn.clicked.connect(self._mirror_backup)
        buttons.addWidget(backup_sync_btn)
        bulk_btn = QPushButton("大批量投递…")
        bulk_btn.setToolTip(
            "上万本时用这个：做成 A-Z 目录树后整批复制进小蓝云盘挂载盘，\n"
            "由客户端自己排队上传，比逐本任务快得多。传完再点『扫描云端并回填』。"
        )
        bulk_btn.clicked.connect(self._bulk)
        buttons.addWidget(bulk_btn)
        buttons.addStretch(1)
        self.root.addLayout(buttons)

        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setPlaceholderText("选中一个账户后点「连接测试」，这里会显示实测的能力清单。")
        self.detail.setMaximumHeight(240)
        self.root.addWidget(self.detail)

        self._rows: list[dict] = []
        self._probe_worker: _AccountProbeWorker | None = None
        self._reclassify_worker: _ReclassifyCloudWorker | None = None
        self._reclassify_progress: QProgressDialog | None = None
        self._review_worker: _ReviewUnfinishedWorker | None = None
        self._review_progress: QProgressDialog | None = None

    def refresh(self) -> None:
        self._rows = self.ctx.accounts.list_accounts()
        self.table.setRowCount(len(self._rows))
        for index, row in enumerate(self._rows):
            extra = row.get("extra") or {}
            test = extra.get("last_test") or {}
            speed = f"{test.get('speed_kbps')} KB/s" if test.get("speed_kbps") else "-"
            limit = extra.get("max_bytes")
            limit_text = f"{limit / 1024 / 1024:.1f} MB" if limit else "-"
            fill_row(
                self.table, index,
                [row["name"], row["role_label"], row["base_url"], row["username"],
                 "是" if row["has_secret"] else "否", speed, limit_text,
                 (test.get("message") or "")[:60]],
                payload=row["id"],
            )

    def _selected(self) -> dict | None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._rows):
            return None
        return self._rows[row]

    def _add(self) -> None:
        if not self.ensure_vault_unlocked("新增网盘账户需要用主密码加密保存密码。"):
            return
        dialog = AccountDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        if not values["password"]:
            QMessageBox.warning(self, "提示", "新增账户必须填写密码。")
            return
        try:
            account_id = self.ctx.accounts.add(**values)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "新增失败", str(exc))
            return
        self.refresh()
        if QMessageBox.question(self, "连接测试", "账户已保存。现在用真实上传探针测试一下连通性？") == QMessageBox.Yes:
            self._test(account_id)

    def _edit(self) -> None:
        account = self._selected()
        if not account:
            return
        if not self.ensure_vault_unlocked("修改网盘账户需要用主密码重新加密密码。"):
            return
        dialog = AccountDialog(self, account)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        if not values["password"]:
            values.pop("password")
        try:
            self.ctx.accounts.update(account["id"], **values)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "保存失败", str(exc))
            return
        self.refresh()

    def _delete(self) -> None:
        account = self._selected()
        if not account:
            return
        if QMessageBox.question(
            self, "删除账户", f"删除账户「{account['name']}」？\n（只删除本地配置，不会动云端文件）"
        ) != QMessageBox.Yes:
            return
        self.ctx.accounts.delete(account["id"])
        self.refresh()

    def _test(self, account_id: int | None = None) -> None:
        account = self._selected()
        target = account_id or (account["id"] if account else None)
        if not target:
            QMessageBox.information(self, "连接测试", "请先选择一个账户。")
            return
        if self._probe_worker is not None and self._probe_worker.isRunning():
            QMessageBox.information(self, "连接测试", "上一次测试还在跑，等它出结果再点一次。")
            return
        name = (account or {}).get("name") or f"#{target}"
        self.detail.setPlainText(
            f"正在实测「{name}」…\n"
            "会依次：读目录 → 读配额 → 建测试目录 → 上传 128KB 探针 → 回读校验 → Range → 移动 → 删除。\n"
            "测试在后台跑，界面不会卡；服务端不响应时最多约一分半自动收尾。"
        )
        self.test_btn.setEnabled(False)
        self._probe_worker = _AccountProbeWorker(self.ctx.accounts, int(target), self)
        self._probe_worker.finished_with.connect(self._on_probe_done)
        self._probe_worker.progress.connect(self._on_probe_step)
        self._probe_worker.start()

    def _on_probe_step(self, text: str) -> None:
        self.detail.appendPlainText(text)

    def _on_probe_done(self, result: dict) -> None:
        self.test_btn.setEnabled(True)
        result = result or {}
        report = result.get("report") or {}
        speed = report.get("speed_kbps_used") or report.get("speed_kbps")
        first = report.get("speed_kbps")
        if speed and first and abs(speed - first) >= 1:
            speed_text = f"{speed:.0f} KB/s（128KB 首测 {first:.0f}，512KB 复测后取此值）"
        else:
            speed_text = f"{speed} KB/s" if speed else "未测出"
        advice_mb = (report.get("max_bytes") or 0) / 1024 / 1024
        cur_mb = float(self.ctx.config.get("webdav_max_mb", 1.9))
        lines = [
            f"结论：{'可用' if result.get('ok') else '不可用'} —— {result.get('message') or '没有返回信息'}",
            "",
            f"认证/列目录：{report.get('auth')} / {report.get('list')}",
            f"建目录：{report.get('mkdir')}    上传：{report.get('upload')}    回读校验：{report.get('verify_size')}",
            f"下载：{report.get('download')}    Range 续传：{report.get('range')}    移动：{report.get('move')}    删除：{report.get('delete')}",
            f"实测上行：{speed_text}",
            f"30 秒内最多传：{advice_mb:.2f} MB    当前设置上限：{cur_mb:.1f} MB"
            + ("  ← 设置偏大，超过的文件会传一半被掐断" if advice_mb and cur_mb > advice_mb * 1.05 else ""),
            f"服务端声明方法：{report.get('methods') or '未声明'}    DAV：{report.get('dav_header') or '未声明'}",
            f"配额：可用 {report.get('quota_avail')} / 已用 {report.get('quota_used')}",
        ]
        for note in report.get("notes") or []:
            lines.append(f"注意：{note}")
        self.detail.setPlainText("\n".join(lines))
        self.refresh()

        # 实测上限比设置还小 → 直接问要不要按实测收紧，免得第一次上传白等 30 秒再 524
        if advice_mb and cur_mb > advice_mb * 1.05:
            want = max(0.2, round(advice_mb, 1))
            if QMessageBox.question(
                self, "上限比实测速度还大",
                f"这个网盘实测只能到 {speed_text}，30 秒最多传 {advice_mb:.2f} MB，\n"
                f"但设置里的单文件上限是 {cur_mb:.1f} MB —— 比这大的文件传到一半会被网关掐断。\n\n"
                f"现在把上限改成 {want:.1f} MB 吗？（以后可在「设置」里随时改回）",
            ) == QMessageBox.Yes:
                self.ctx.config.set("webdav_max_mb", want)
                self.ctx.config.save()
                self.detail.appendPlainText(f"\n已把「WebDAV 单文件安全上限」改成 {want:.1f} MB。")

    def _browse(self) -> None:
        account = self._selected()
        if not account:
            QMessageBox.information(self, "浏览云端目录", "请先选择一个账户。")
            return
        try:
            client = self.ctx.accounts.client(account["id"])
            items = client.list_dir("")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "浏览失败", str(exc))
            return
        lines = [f"{account['name']} 根目录（{len(items) - 1} 项）：", ""]
        for item in items:
            prefix = "[目录]" if item.is_dir else "[文件]"
            size = "" if item.is_dir else f"  {item.size}B"
            lines.append(f"{prefix} {item.name}{size}")
        self.detail.setPlainText("\n".join(lines))

    def _upload_all(self) -> None:
        try:
            files = self.ctx.upload.pending_files()
            if not files:
                QMessageBox.information(self, "上传", "没有待上传的文件。")
                return
            confirmed, overwrite = prompts.ask_upload_confirm(
                self, "上传全部",
                f"把 {len(files)} 个文件上传到主网盘。",
                check_text="同时覆盖云端同名旧版本（不勾选则逐本确认）",
                informative="不勾选时，云端已有同名但大小不同的文件会停下等你确认；"
                "勾选后直接用本地当前版顶替云端旧版。",
            )
            if not confirmed:
                return
            if not confirm_oversize(self, self.ctx, files):
                return
            self.ctx.upload.enqueue([f["file_id"] for f in files], overwrite=overwrite)
            QMessageBox.information(self, "已加入队列", "已提交到任务中心，可在「任务中心」查看进度。")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "无法上传", str(exc))

    def _reclassify_cloud(self) -> None:
        if not self.ensure_vault_unlocked("云端重新归类需要读取加密保存的网盘密码。"):
            return
        if self._reclassify_worker is not None and self._reclassify_worker.isRunning():
            QMessageBox.information(self, "云端归类", "上一次归类还在跑，等它出结果再点一次。")
            return
        if QMessageBox.question(
            self, "云端重新归类",
            "把所有已上云的书按本地库当前的完结状态、书名重新归到正确目录。\n"
            "走服务端移动，不下载正文；已经在正确目录的会自动跳过。\n\n现在开始？",
        ) != QMessageBox.Yes:
            return
        self.reclassify_btn.setEnabled(False)
        self._reclassify_progress = QProgressDialog("正在云端重新归类…", "取消", 0, 1, self)
        self._reclassify_progress.setWindowTitle("云端重新归类")
        self._reclassify_progress.setWindowModality(Qt.WindowModal)
        self._reclassify_progress.setMinimumDuration(0)
        self._reclassify_worker = _ReclassifyCloudWorker(self.ctx, self)
        self._reclassify_progress.canceled.connect(self._reclassify_worker.request_stop)
        self._reclassify_worker.progress.connect(self._on_reclassify_progress)
        self._reclassify_worker.finished_with.connect(self._on_reclassify_done)
        self._reclassify_worker.start()

    def _on_reclassify_progress(self, index: int, total: int) -> None:
        if self._reclassify_progress is None:
            return
        if total > self._reclassify_progress.maximum():
            self._reclassify_progress.setMaximum(total)
        self._reclassify_progress.setValue(index)
        QApplication.processEvents()

    def _on_reclassify_done(self, result: dict) -> None:
        self.reclassify_btn.setEnabled(True)
        if self._reclassify_progress is not None:
            self._reclassify_progress.close()
        result = result or {}
        moved = result.get("moved") or []
        skipped = result.get("skipped") or 0
        failed = result.get("failed") or []
        text = f"云端归类完成：归位 {len(moved)} 本，已一致跳过 {skipped} 本。"
        if failed:
            text += f"\n{len(failed)} 本失败：" + "；".join(str(x) for x in failed[:5])
        QMessageBox.information(self, "云端归类", text)
        self.refresh()

    _REVIEW_LABELS = {
        "verified": "已补登记（哈希一致）",
        "verified_size_only": "已补登记（仅大小核验）",
        "pending_hash": "待复核哈希",
        "conflict": "冲突待人工（哈希不一致）",
        "hash_mismatch": "冲突待人工（哈希不一致）",
        "missing": "远端不存在",
        "size_mismatch": "大小不一致",
        "check_failed": "核查失败",
        "already_verified": "已校验",
    }

    def _review_unfinished(self) -> None:
        if not self.ensure_vault_unlocked("复核待核验上传需要读取加密保存的网盘密码。"):
            return
        if self._review_worker is not None and self._review_worker.isRunning():
            QMessageBox.information(self, "复核待核验", "上一次复核还在跑，等它出结果再点一次。")
            return
        if QMessageBox.question(
            self, "复核待核验上传",
            "核查还在待核验/结果未知的上传记录：先只读核对远端，远端存在且大小一致的"
            "继续做 SHA256 核验后补登记。\n\n不会重传、不覆盖、不删除云端文件；"
            "远端不存在或大小不一致的会保留记录，交人工处理。\n\n现在开始？",
        ) != QMessageBox.Yes:
            return
        self.review_btn.setEnabled(False)
        self._review_progress = QProgressDialog("正在复核待核验上传…", "取消", 0, 1, self)
        self._review_progress.setWindowTitle("复核待核验上传")
        self._review_progress.setWindowModality(Qt.WindowModal)
        self._review_progress.setMinimumDuration(0)
        self._review_worker = _ReviewUnfinishedWorker(self.ctx, self)
        self._review_progress.canceled.connect(self._review_worker.request_stop)
        self._review_worker.progress.connect(self._on_review_progress)
        self._review_worker.finished_with.connect(self._on_review_done)
        self._review_worker.start()

    def _on_review_progress(self, index: int, total: int) -> None:
        if self._review_progress is None:
            return
        if total > self._review_progress.maximum():
            self._review_progress.setMaximum(total)
        self._review_progress.setValue(index)
        QApplication.processEvents()

    def _on_review_done(self, result: dict) -> None:
        self.review_btn.setEnabled(True)
        if self._review_progress is not None:
            self._review_progress.close()
        result = result or {}
        error = result.get("error")
        by = result.get("by_conclusion") or {}
        total = result.get("total") or 0
        if error:
            QMessageBox.warning(self, "复核待核验", f"复核异常：{error}")
            return
        if total == 0:
            QMessageBox.information(self, "复核待核验", "没有待核验/结果未知的上传记录。")
            return
        lines = [f"复核完成，共 {total} 条："]
        for conclusion, count in sorted(by.items(), key=lambda kv: -kv[1]):
            label = self._REVIEW_LABELS.get(conclusion, conclusion)
            lines.append(f"· {label}：{count}")
        QMessageBox.information(self, "复核待核验上传", "\n".join(lines))
        self.refresh()

    def _bulk(self) -> None:
        dialog = BulkDeliveryDialog(self.ctx, self)
        dialog.exec()

    def _mirror_backup(self) -> None:
        if not self.ctx.backup_mirror.backup_accounts():
            QMessageBox.information(
                self, "同步备份盘",
                "还没有备份网盘账户：点「新增账户」，角色选成「备份网盘」。",
            )
            return
        plan = self.ctx.backup_mirror.missing_plan()
        if not plan:
            QMessageBox.information(self, "同步备份盘", "备份盘已是最新，没有需要补传的正本。")
            return
        if QMessageBox.question(
            self, "同步备份盘",
            f"把 {len(plan)} 个正本补缺到备份网盘？本地已清理的会从主盘回源再传。",
        ) != QMessageBox.Yes:
            return

        def work() -> None:
            try:
                result = self.ctx.backup_mirror.mirror_missing()
                QTimer.singleShot(0, lambda: self._after_mirror(result))
            except Exception as exc:  # noqa: BLE001
                from ..core.logs import get_logger
                get_logger().warning("备份镜像失败", exc_info=True)
                QTimer.singleShot(0, lambda: QMessageBox.warning(self, "同步备份盘", str(exc)))

        threading.Thread(target=work, name="backup-mirror", daemon=True).start()

    def _after_mirror(self, result: dict) -> None:
        failed = result.get("failed") or []
        text = f"备份盘已补传 {result.get('mirrored', 0)} 份。"
        if failed:
            text += f"\n失败 {len(failed)} 个（列前 4 个）：" + "；".join(failed[:4])
        QMessageBox.information(self, "同步备份盘", text)
        self.refresh()
        self.refresh()


# ================= 多卷 / 番外合并 =================
class MergeDialog(QDialog):
    """选择要合并的卷目与输出方式。"""

    COL_CHECK, COL_KIND, COL_LABEL, COL_FMT, COL_CHARS, COL_PATH, COL_STATE = range(7)

    def __init__(self, ctx, book_id: str, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.book_id = book_id
        detail = ctx.library.book_detail(book_id) or {}
        self.book_title = detail.get("title") or "未命名"
        self.setWindowTitle(f"合并多卷 / 番外 —— 《{self.book_title}》")
        self.resize(1000, 500)

        root = QVBoxLayout(self)
        hint = QLabel(
            "只合并能提取正文的 TXT / EPUB；PDF、MOBI、AZW 无法提取正文，表格里会标红说明。"
            "合并结果统一输出为 UTF-8（无 BOM）TXT，同名文件自动改名，绝不覆盖。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["并入", "类型", "卷名 / 番外名", "格式", "字数", "本地文件", "状态"])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        for index, width in enumerate([44, 50, 180, 46, 60, 230, 290]):
            self.table.setColumnWidth(index, width)
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        root.addWidget(self.table, 0)

        form = QFormLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        self.mode_box = QComboBox()
        self.mode_box.addItem("多卷正文（按卷号合并）", ContentKind.MAIN)
        self.mode_box.addItem("番外（按编号合并）", ContentKind.EXTRA)
        self.mode_box.setFixedHeight(30)
        self.mode_box.setFixedWidth(320)
        self.mode_box.currentIndexChanged.connect(self._reset_checks)
        form.addRow("合并内容", self.mode_box)

        self.head_box = QCheckBox("每一卷前插入卷名小标题")
        self.head_box.setChecked(True)
        form.addRow("", self.head_box)

        out_row = QHBoxLayout()
        self.out_edit = QLineEdit(str(ctx.merge.default_output(book_id, ContentKind.MAIN)))
        self.out_edit.setFixedHeight(30)
        out_row.addWidget(self.out_edit, 1)
        browse = QPushButton("另存为…")
        browse.setFixedHeight(30)
        browse.clicked.connect(self._browse)
        out_row.addWidget(browse)
        form.addRow("输出文件", out_row)

        self.upload_box = QCheckBox("合并后自动加入上传队列")
        if ctx.upload._primary_id():
            self.upload_box.setChecked(True)
        else:
            self.upload_box.setEnabled(False)
            self.upload_box.setToolTip("还没有启用的主网盘账户，请先在「网盘账户」里添加")
        form.addRow("", self.upload_box)
        root.addLayout(form)

        self.tip = QLabel("")
        self.tip.setObjectName("hint")
        root.addWidget(self.tip)
        root.addStretch(1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("开始合并")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._rows = ctx.merge.candidates(book_id)
        self._fill()

    # ---------- 填充 ----------
    def _fill(self) -> None:
        self.table.setRowCount(len(self._rows))
        for index, row in enumerate(self._rows):
            check = QTableWidgetItem("")
            if row["available"]:
                check.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                check.setCheckState(Qt.Unchecked)
            else:
                check.setFlags(Qt.NoItemFlags)
            self.table.setItem(index, self.COL_CHECK, check)
            values = [
                "正文" if row["kind"] == ContentKind.MAIN else "番外",
                row["label"],
                (row["format"] or "-").upper(),
                f"{row['chars']:,}" if row["chars"] else "-",
                Path(row["path"]).name if row["path"] else "-",
                row["reason"],
            ]
            for offset, value in enumerate(values, start=1):
                item = QTableWidgetItem(str(value))
                item.setToolTip(row["path"] if offset == 5 and row["path"] else str(value))
                if not row["available"]:
                    item.setForeground(QColor(palette()["muted2"]))
                self.table.setItem(index, offset, item)
        self.table.resizeRowsToContents()
        content_height = self.table.horizontalHeader().height()
        content_height += sum(self.table.rowHeight(i) for i in range(self.table.rowCount())) + 2
        self.table.setFixedHeight(max(140, min(380, content_height)))
        self._reset_checks()

    def _reset_checks(self, *_args) -> None:
        mode = self.mode_box.currentData() or ContentKind.MAIN
        self.out_edit.setText(str(self.ctx.merge.default_output(self.book_id, mode)))
        selected = 0
        for index, row in enumerate(self._rows):
            check = self.table.item(index, self.COL_CHECK)
            if check is None:
                continue
            if not row["available"]:
                check.setCheckState(Qt.Unchecked)
                continue
            enabled_mode = row["kind"] == mode
            check.setCheckState(Qt.Checked if enabled_mode else Qt.Unchecked)
            if enabled_mode:
                selected += 1
        total = sum(1 for r in self._rows if r["available"])
        self.tip.setText(f"可合并 {total} 项，当前已勾选 {selected} 项。")

    def _browse(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "合并结果另存为", self.out_edit.text(), "*.txt")
        if path:
            self.out_edit.setText(path)

    # ---------- 提交 ----------
    def _selected_rows(self) -> list[dict]:
        chosen = []
        for index, row in enumerate(self._rows):
            check = self.table.item(index, self.COL_CHECK)
            if check is not None and check.checkState() == Qt.Checked:
                chosen.append(row)
        return chosen

    def _on_accept(self) -> None:
        chosen = self._selected_rows()
        if not chosen:
            QMessageBox.warning(self, "合并", "请至少勾选一项要合并的内容。")
            return
        kinds = {row["kind"] for row in chosen}
        if len(kinds) > 1:
            QMessageBox.warning(self, "合并", "正文和番外请分开合并：勾选同一类型，或切换“合并内容”。")
            return
        mode = self.mode_box.currentData() or ContentKind.MAIN
        if kinds != {mode}:
            QMessageBox.warning(self, "合并", "当前「合并内容」与已勾选内容的类型不一致，请切换后再试。")
            return
        if len(chosen) == 1:
            answer = QMessageBox.question(
                self, "只有一项",
                "只勾选了一项，合并后与原文件内容基本相同。仍要生成合集吗？",
            )
            if answer != QMessageBox.Yes:
                return

        out = self.out_edit.text().strip()
        if not out:
            QMessageBox.warning(self, "合并", "请填写输出文件路径。")
            return
        if not out.lower().endswith(".txt"):
            out += ".txt"
            self.out_edit.setText(out)
        if Path(out).exists():
            answer = QMessageBox.question(
                self, "同名文件已存在",
                "输出位置已有同名文件，将继续合并并自动改名（不覆盖原文件）。是否继续？",
            )
            if answer != QMessageBox.Yes:
                return
        try:
            task_id = self.ctx.merge.enqueue(
                self.book_id,
                [row["content_id"] for row in chosen],
                out,
                mode,
                self.head_box.isChecked(),
                self.upload_box.isChecked(),
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "无法合并", str(exc))
            return
        self.task_id = task_id
        self.accept()


# ================= 云端对账（只读概览） =================
class CloudReconcilePage(BasePage):
    """本地台账 / 云端台账 / 客户端队列三套口径的只读对照面板。

    只读：不改书库、不动云端、不下载正文。数字来自 library.db 台账与
    云盘客户端本地索引库 meta.db（task_queue / file_metadata）。
    """

    def __init__(self, ctx):
        super().__init__(ctx)
        header = QHBoxLayout()
        title = QLabel("云端对账")
        title.setObjectName("title")
        header.addWidget(title)
        header.addStretch(1)
        refresh_btn = QPushButton("刷新")
        refresh_btn.setObjectName("primary")
        refresh_btn.clicked.connect(self.refresh)
        header.addWidget(refresh_btn)
        self.root.addLayout(header)

        hint = QLabel(
            "下面分三套口径对照：软件台账（准）、云端记录、客户端上传队列。"
            "客户端队列是历次投递叠加的历史记录，残留的排队/失败条数不代表云端缺书；"
            "判断云端到底缺几本，以云端台账那一栏为准。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.root.addWidget(hint)

        # 1. 本地书库台账
        box_local = QGroupBox("本地书库台账")
        local_layout = QGridLayout(box_local)
        self.local_labels: dict[str, QLabel] = {}
        for col, key in enumerate(("在架书", "回收站", "当前版文件")):
            name = QLabel(key)
            value = QLabel("—")
            value.setObjectName("statValue")
            local_layout.addWidget(name, 0, col * 2)
            local_layout.addWidget(value, 0, col * 2 + 1)
            self.local_labels[key] = value
        self.root.addWidget(box_local)

        # 2. 云端台账
        box_cloud = QGroupBox("云端台账（在架当前版对应的云端记录）")
        cloud_layout = QVBoxLayout(box_cloud)
        self.cloud_table = make_table(
            ["云端状态", "数量", "说明"], [150, 90, 420]
        )
        cloud_layout.addWidget(self.cloud_table)
        self.root.addWidget(box_cloud)

        # 3. 客户端上传队列
        box_queue = QGroupBox("客户端上传队列（meta.db · 历史记录）")
        queue_layout = QVBoxLayout(box_queue)
        self.queue_table = make_table(["队列状态", "条数"], [160, 100])
        queue_layout.addWidget(self.queue_table)
        self.fail_table = make_table(["失败分类", "条数", "样例"], [170, 90, 420])
        queue_layout.addWidget(self.fail_table)
        self.root.addWidget(box_queue)

        # 4. 本轮投递清单
        box_manifest = QGroupBox("本轮投递清单")
        manifest_layout = QGridLayout(box_manifest)
        self.manifest_labels: dict[str, QLabel] = {}
        for col, key in enumerate(("清单条数", "队列已完成", "队列排队", "队列失败", "未在队列", "索引已就位")):
            name = QLabel(key)
            value = QLabel("—")
            manifest_layout.addWidget(name, 0, col * 2)
            manifest_layout.addWidget(value, 0, col * 2 + 1)
            self.manifest_labels[key] = value
        self.root.addWidget(box_manifest)

        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setObjectName("hintLabel")
        self.root.addWidget(self.note)

        self.refresh()

    # ---- 数据采集 ----
    def _local_cloud_counts(self) -> dict:
        from sqlalchemy import text
        out = {"在架书": 0, "回收站": 0, "当前版文件": 0, "cloud": {}}
        with self.ctx.db.session() as s:
            out["在架书"] = s.execute(
                text("select count(*) from books where deleted_at is null")
            ).scalar() or 0
            out["回收站"] = s.execute(
                text("select count(*) from books where deleted_at is not null")
            ).scalar() or 0
            rows = s.execute(text("""
                select coalesce(cl.state, '(无云端记录)') state, count(*) n
                from book_files f
                join book_contents c on c.content_id=f.content_id
                join books b on b.book_id=c.book_id and b.deleted_at is null
                left join file_locations cl on cl.file_id=f.file_id and cl.kind='cloud'
                where f.is_current=1
                group by 1
            """)).all()
            out["当前版文件"] = sum(r[1] for r in rows)
            out["cloud"] = {r[0]: r[1] for r in rows}
        return out

    @staticmethod
    def _fail_kind(err: str) -> str:
        e = str(err or "")
        if "Login required" in e:
            return "登录态失效（需重登客户端）"
        if "error sending request" in e or "Connection" in e or "reset" in e.lower():
            return "网络 / 网关错误"
        if "failed to get file info" in e:
            return "上传后校验失败"
        if "failed to create upload session" in e or "failed to upload file" in e:
            return "创建上传会话失败"
        return "其他"

    def _queue_counts(self) -> tuple[dict, list[tuple[str, int, str]]]:
        import sqlite3
        from pathlib import Path as _P
        meta = _P.home() / ".cloudreve" / "meta.db"
        queue: dict[str, int] = {}
        fails: list[tuple[str, int, str]] = []
        if not meta.is_file():
            return queue, fails
        con = sqlite3.connect(f"file:{meta}?mode=ro", uri=True)
        try:
            for st, n in con.execute(
                "select status, count(*) from task_queue group by status"
            ).fetchall():
                queue[st] = n
            rows = con.execute("select local_path, error from task_queue where status='failed'").fetchall()
            bucket: dict[str, list[str]] = {}
            for path, err in rows:
                kind = self._fail_kind(err)
                bucket.setdefault(kind, []).append(str(path or ""))
            for kind, paths in sorted(bucket.items(), key=lambda kv: -len(kv[1])):
                sample = _P(paths[0]).name if paths else ""
                fails.append((kind, len(paths), sample))
        finally:
            con.close()
        return queue, fails

    def _manifest_stats(self) -> dict:
        import csv
        from pathlib import Path as _P
        import sqlite3
        cfg = self.ctx.config
        root = _P(cfg.get("bulk_delivery_root") or (cfg.data_root / "UploadReady"))
        manifest = root / "上传清单.csv"
        stats = {"清单条数": 0, "队列已完成": 0, "队列排队": 0, "队列失败": 0,
                 "未在队列": 0, "索引已就位": 0}
        if not manifest.is_file():
            return stats
        try:
            rows = list(csv.DictReader(manifest.open(encoding="utf-8-sig", newline="")))
        except Exception:
            return stats
        names = {_P(r["云端相对路径"]).name for r in rows
                 if (r.get("处理结果") or "") in ("hardlink", "copy")}
        stats["清单条数"] = len(names)
        if not names:
            return stats
        meta = _P.home() / ".cloudreve" / "meta.db"
        if not meta.is_file():
            stats["未在队列"] = len(names)
            return stats
        con = sqlite3.connect(f"file:{meta}?mode=ro", uri=True)
        try:
            by_status: dict[str, set] = {}
            for st, path in con.execute("select status, local_path from task_queue"):
                by_status.setdefault(st, set()).add(_P(path).name)
            done = names & by_status.get("completed", set())
            rest = names - done
            fail = rest & by_status.get("failed", set())
            rest = rest - fail
            pend = rest & by_status.get("pending", set())
            stats["队列已完成"] = len(done)
            stats["队列排队"] = len(pend)
            stats["队列失败"] = len(fail)
            stats["未在队列"] = len(names - done - pend - fail)
            meta_names = {_P(x[0]).name for x in con.execute(
                "select local_path from file_metadata where is_folder=0")}
            stats["索引已就位"] = len(names & meta_names)
        finally:
            con.close()
        return stats

    def refresh(self) -> None:
        try:
            local = self._local_cloud_counts()
        except Exception as exc:  # noqa: BLE001
            self.note.setText(f"读取本地台账失败：{exc}")
            return
        for key, value in self.local_labels.items():
            value.setText(f"{local[key]:,}")

        cloud_desc = {
            "verified": "云端有正本，大小对得上、已校验",
            "stale": "云端是旧版本，本地已换新，待补传顶替",
            "archived": "旧副本归档留档，不算缺",
            "trashed": "云端回收站",
            "(无云端记录)": "本地有，云端完全没传上去",
        }
        order = ["verified", "stale", "archived", "trashed", "(无云端记录)"]
        cloud = local["cloud"]
        self.cloud_table.setRowCount(0)
        row = 0
        for state in order:
            if state not in cloud:
                continue
            self.cloud_table.insertRow(row)
            fill_row(self.cloud_table, row, [state, f"{cloud[state]:,}", cloud_desc.get(state, "")])
            row += 1
        missing = cloud.get("stale", 0) + cloud.get("(无云端记录)", 0)

        queue, fails = self._queue_counts()
        queue_desc = {
            "completed": "客户端已完成上传",
            "running": "正在上传",
            "pending": "排队中（含历史残留）",
            "failed": "失败（含历史残留）",
            "cancelled": "已取消",
        }
        self.queue_table.setRowCount(0)
        row = 0
        for st in ("completed", "running", "pending", "failed", "cancelled"):
            if st not in queue:
                continue
            self.queue_table.insertRow(row)
            fill_row(self.queue_table, row, [st, f"{queue[st]:,}", queue_desc.get(st, "")])
            row += 1
        self.fail_table.setRowCount(0)
        row = 0
        for kind, n, sample in fails:
            self.fail_table.insertRow(row)
            fill_row(self.fail_table, row, [kind, f"{n:,}", sample])
            row += 1

        manifest = self._manifest_stats()
        for key, value in self.manifest_labels.items():
            value.setText(f"{manifest[key]:,}")

        self.note.setText(
            f"口径提示：待补传 ≈ 云端台账 stale {cloud.get('stale', 0)} + 无记录 "
            f"{cloud.get('(无云端记录)', 0)} = {missing} 本；"
            f"投递清单 {manifest['清单条数']} 本，客户端队列已完成 {manifest['队列已完成']}、"
            f"排队 {manifest['队列排队']}、失败 {manifest['队列失败']}、未在队列 {manifest['未在队列']}。"
            "索引已就位只代表本地挂载索引里有记录，不等于云端已确认。"
        )


# ================= 待删队列 =================
class _PurgeScanWorker(QThread):
    """后台跑定级扫描：判定并入待删队列（默认不回填两星铺底，口径另议）。"""

    progress = Signal(str)
    finished_with = Signal(dict)

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx

    def run(self) -> None:
        try:
            got = self.ctx.purge_queue.run_rating_scan(
                apply=False,
                progress=lambda done, total: self.progress.emit(f"定级扫描 {done}/{total}"),
                should_stop=lambda: self.isInterruptionRequested())
        except Exception as exc:  # noqa: BLE001
            got = {"error": f"{type(exc).__name__}：{exc}"}
        self.finished_with.emit(got)


class _PurgeProcessWorker(QThread):
    """后台批量消费待删队列：归档剔条目 → 备份盘跟随删 → purge 连云端清台账。"""

    progress = Signal(str)
    finished_with = Signal(dict)

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx

    def run(self) -> None:
        try:
            got = self.ctx.purge_queue.process_purge(
                progress=lambda done, total: self.progress.emit(f"清理 {done}/{total}"),
                should_stop=lambda: self.isInterruptionRequested())
        except Exception as exc:  # noqa: BLE001
            got = {"error": f"{type(exc).__name__}：{exc}"}
        self.finished_with.emit(got)


class PurgeQueuePage(BasePage):
    """待删队列：扫描定级入队 → 人工确认批量清除 → 失败可重入队。"""

    STATUS_TEXT = {"pending": "待删", "done": "已清除", "failed": "失败"}

    def __init__(self, ctx):
        super().__init__(ctx)
        header = QHBoxLayout()
        title = QLabel("待删队列")
        title.setObjectName("title")
        header.addWidget(title)
        header.addStretch(1)
        self.root.addLayout(header)

        hint = QLabel(
            "定级扫描命中的硬损坏 / 过短残篇 / 重复副本先落这里待删；存疑批不进队列。"
            "「批量清除」走正规删除链路：剔归档条目 → 备份盘跟随删 → 清本地与云端台账。"
            "删除前可在清单里核对书名与理由。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.root.addWidget(hint)

        self.table = make_table(
            ["书名", "作者", "完结", "字数", "章节", "判据理由", "状态", "入队时间", "失败信息"],
            [300, 120, 80, 80, 60, 260, 70, 150, 220],
        )
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.root.addWidget(self.table)

        buttons = QHBoxLayout()
        self.scan_btn = QPushButton("扫描定级并入队")
        self.scan_btn.clicked.connect(self._scan)
        self.process_btn = QPushButton("批量清除待删")
        self.process_btn.clicked.connect(self._process)
        self.requeue_btn = QPushButton("失败重入队")
        self.requeue_btn.clicked.connect(self._requeue)
        refresh_btn = QPushButton("刷新")
        refresh_btn.clicked.connect(self.refresh)
        for btn in (self.scan_btn, self.process_btn, self.requeue_btn, refresh_btn):
            buttons.addWidget(btn)
        buttons.addStretch(1)
        self.count_label = QLabel("")
        self.count_label.setObjectName("hint")
        buttons.addWidget(self.count_label)
        self.root.addLayout(buttons)

        self._rows: list[dict] = []
        self._scan_worker: _PurgeScanWorker | None = None
        self._proc_worker: _PurgeProcessWorker | None = None

    def refresh(self) -> None:
        self._rows = self.ctx.purge_queue.entries()
        self.table.setRowCount(len(self._rows))
        for index, entry in enumerate(self._rows):
            snap = entry.get("snapshot") or {}
            fill_row(self.table, index, [
                snap.get("title", ""), snap.get("author", ""), snap.get("completion", ""),
                f"{snap.get('chars', 0):,}", snap.get("chapter_count", 0),
                entry.get("reason", ""), self.STATUS_TEXT.get(entry["status"], entry["status"]),
                format_local_time(entry.get("created_at")), entry.get("message", ""),
            ], payload=entry["book_id"])
        st = self.ctx.purge_queue.stats()
        self.count_label.setText(
            f"待删 {st.get('pending', 0)}　已清除 {st.get('done', 0)}　失败 {st.get('failed', 0)}")

    # ---------- 扫描 ----------
    def _scan(self) -> None:
        if self._scan_worker and self._scan_worker.isRunning():
            return
        self.scan_btn.setEnabled(False)
        self._scan_worker = _PurgeScanWorker(self.ctx, self)
        self._scan_worker.progress.connect(self.count_label.setText)
        self._scan_worker.finished_with.connect(self._on_scan_done)
        self._scan_worker.start()

    def _on_scan_done(self, got: dict) -> None:
        self.scan_btn.setEnabled(True)
        if "error" in got:
            QMessageBox.warning(self, "定级扫描", got["error"])
        else:
            en = got.get("enqueue", {})
            QMessageBox.information(
                self, "定级扫描",
                f"扫描 {got.get('scan', 0)} 本；新入队 {en.get('enqueued', 0)}，"
                f"存疑 {en.get('suspect', 0)}，普通 {en.get('normal', 0)}。")
        self.refresh()

    # ---------- 批量清除 ----------
    def _process(self) -> None:
        pending = [r for r in self._rows if r["status"] == "pending"]
        if not pending:
            QMessageBox.information(self, "批量清除", "没有待删条目。")
            return
        names = [(r.get("snapshot") or {}).get("title", "") for r in pending]
        if QMessageBox.question(
            self, "批量清除",
            f"将彻底删除待删 {len(pending)} 本（归档条目 / 备份盘 / 本地与云端台账一并清除）：\n"
            + "\n".join("· " + n for n in names[:8])
            + ("\n…" if len(names) > 8 else "")
            + "\n\n删除后不可恢复，继续？",
        ) != QMessageBox.Yes:
            return
        if self._proc_worker and self._proc_worker.isRunning():
            return
        self.process_btn.setEnabled(False)
        self._proc_worker = _PurgeProcessWorker(self.ctx, self)
        self._proc_worker.progress.connect(self.count_label.setText)
        self._proc_worker.finished_with.connect(self._on_process_done)
        self._proc_worker.start()

    def _on_process_done(self, got: dict) -> None:
        self.process_btn.setEnabled(True)
        if "error" in got:
            QMessageBox.warning(self, "批量清除", got["error"])
        else:
            QMessageBox.information(
                self, "批量清除",
                f"完成：成功 {got.get('done', 0)}，失败 {got.get('failed', 0)}。")
        self.refresh()

    # ---------- 失败重试 ----------
    def _requeue(self) -> None:
        n = self.ctx.purge_queue.requeue_failed()
        QMessageBox.information(self, "失败重入队", f"已把 {n} 条失败条目重新置回待删。")
        self.refresh()
