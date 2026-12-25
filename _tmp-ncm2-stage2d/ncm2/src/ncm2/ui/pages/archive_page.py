"""归档浏览与版本历史只读视图（D8-5 R1）。

跨书归档条目分页列表 + 选中条目的版本历史 / 归档明细只读展示。

只读边界（严格保持，与规划 §5.1 / §2.4 一致）：
- 列表与详情只读取 ``book_archive_entries`` / ``book_versions`` 留痕，不触发重新核验、
  不调用 ``verify_book`` / ``archive`` / ``reconcile_pending`` 等任何回写方法；
- 核验只在用户主动选择单条 / 单书后按需、异步触发；单条核验只核验该条，不连带
  同书其他条目；单书核验才覆盖该书全部条目；观察结果只在本次会话内存留，不落库；
- 不提供任何写、删、覆盖、回刷、云端触发入口；路径 / 指纹 / 文件名经展示层脱敏。
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...library.models import (
    OBS_HASH_MISMATCH,
    OBS_INACCESSIBLE,
    OBS_LINK_CONFLICT,
    OBS_LINK_MISSING,
    OBS_MISSING,
    OBS_OK,
    OBS_PATH_INVALID,
    OBS_SIZE_MISMATCH,
    OBS_VERSION_MISSING,
)
from ...library.orm import (
    ARCHIVE_KIND_CHANGED,
    ARCHIVE_KIND_DUPLICATE,
    ARCHIVE_KIND_INITIAL,
    ARCHIVE_STATUS_MISMATCH,
    ARCHIVE_STATUS_MISSING,
    ARCHIVE_STATUS_PENDING,
    ARCHIVE_STATUS_REJECTED,
    ARCHIVE_STATUS_VERIFIED,
)


def _fmt_time(value) -> str:
    if value is None:
        return "—"
    try:
        return value.strftime("%Y-%m-%d %H:%M")
    except (AttributeError, ValueError):
        return str(value)


def _short_sha(sha: str) -> str:
    if not sha:
        return "未知"
    return sha[:8]


_ARCHIVE_STATUS_LABELS = {
    ARCHIVE_STATUS_VERIFIED: "已核验",
    ARCHIVE_STATUS_PENDING: "待核验",
    ARCHIVE_STATUS_MISSING: "副本缺失",
    ARCHIVE_STATUS_MISMATCH: "校验不一致",
    ARCHIVE_STATUS_REJECTED: "已拒绝",
}

_ARCHIVE_KIND_LABELS = {
    ARCHIVE_KIND_INITIAL: "初始归档",
    ARCHIVE_KIND_CHANGED: "变更归档",
    ARCHIVE_KIND_DUPLICATE: "共享副本",
}

_OBSERVED_LABELS = {
    OBS_OK: "当前检查通过",
    OBS_MISSING: "副本缺失",
    OBS_SIZE_MISMATCH: "大小不一致",
    OBS_HASH_MISMATCH: "哈希不一致",
    OBS_PATH_INVALID: "路径异常",
    OBS_INACCESSIBLE: "无法检查",
    OBS_LINK_MISSING: "资料关联缺失",
    OBS_VERSION_MISSING: "版本不存在",
    OBS_LINK_CONFLICT: "归属冲突",
}

_COLUMNS = ("版本", "类型", "记录状态", "本次观察", "大小", "路径", "指纹", "时间")
_PAGE_SIZE = 20


def _label(mapping: dict[str, str], value: str) -> str:
    return mapping.get(value or "", "未知")


class _ProbeWorker(QObject):
    """后台只读核验 worker：在独立线程跑只读探针，结果经信号回主线程。"""

    finished = Signal(str, str, object, object)
    # 进度信号：(scope, target, done, total)；仅本次会话观察，不落库。
    progress = Signal(str, str, int, int)

    def __init__(self, probe, scope: str, target: str) -> None:
        super().__init__()
        self._probe = probe
        self._scope = scope
        self._target = target

    def run(self) -> None:
        result = None
        error = None
        try:
            if self._scope == "entry":
                self.progress.emit("entry", self._target, 0, 1)
                result = self._probe.probe_entry(self._target)
                self.progress.emit("entry", self._target, 1, 1)
            else:
                def _on_progress(done: int, total: int) -> None:
                    self.progress.emit("book", self._target, done, total)

                result = self._probe.probe_entries_with_progress(self._target, _on_progress)
        except Exception as exc:  # noqa: BLE001 - 观察失败不吞掉，交主线程展示
            error = exc
        self.finished.emit(self._scope, self._target, result, error)


class ArchivePage(QWidget):
    """归档浏览 / 版本历史只读页。"""

    def __init__(
        self,
        archive_service,
        history_reader,
        archive_probe,
        parent: QWidget | None = None,
        presentation: object | None = None,
    ) -> None:
        super().__init__(parent)
        self._svc = archive_service
        self._history = history_reader
        self._probe = archive_probe
        self._pres = presentation

        self._page = 1
        self._total = 0
        self._rows: list = []
        self._selected = None
        # 本次会话内存中的只读观察结果：entry_id -> ArchiveProbeResult；不落库。
        self._probes: dict[str, object] = {}
        self._probing = False
        # 最近一次进度 (done, total)，仅本次会话内存；核验结束清空。
        self._last_progress: tuple[int, int] | None = None
        # 本次会话进度轨迹：(scope, done, total)；仅内存留痕，不落库、不写文件。
        self._progress_history: list[tuple[str, int, int]] = []
        # 测试可注入同步 runner；生产路径走 QThread 异步。
        self._probe_runner = None
        self._thread = None
        self._worker = None

        self._build_ui()
        self.refresh()

    # ---- 界面 ----

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel("归档浏览")
        title.setObjectName("Title")
        top.addWidget(title)
        top.addStretch(1)

        self.prev_btn = QPushButton("上一页")
        self.prev_btn.clicked.connect(self._prev_page)
        self.next_btn = QPushButton("下一页")
        self.next_btn.clicked.connect(self._next_page)
        self.page_label = QLabel("")
        top.addWidget(self.prev_btn)
        top.addWidget(self.page_label)
        top.addWidget(self.next_btn)

        self.probe_entry_btn = QPushButton("核验本条")
        self.probe_entry_btn.clicked.connect(self._probe_selected_entry)
        self.probe_book_btn = QPushButton("核验整本")
        self.probe_book_btn.clicked.connect(self._probe_selected_book)
        top.addWidget(self.probe_entry_btn)
        top.addWidget(self.probe_book_btn)
        root.addLayout(top)

        self.table = QTableWidget(0, len(_COLUMNS))
        self.table.setHorizontalHeaderLabels(_COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.itemSelectionChanged.connect(self._on_select)
        root.addWidget(self.table, stretch=1)

        self.progress_label = QLabel("")
        self.progress_label.setObjectName("Stat")
        root.addWidget(self.progress_label)

        self.stat_label = QLabel("")
        self.stat_label.setObjectName("Stat")
        root.addWidget(self.stat_label)

        detail_title = QLabel("版本历史 / 归档明细")
        detail_title.setObjectName("Title")
        root.addWidget(detail_title)
        self.version_list = QListWidget()
        self.version_list.setEditTriggers(QListWidget.NoEditTriggers)
        self.version_list.setDragEnabled(False)
        self.archive_list = QListWidget()
        self.archive_list.setEditTriggers(QListWidget.NoEditTriggers)
        self.archive_list.setDragEnabled(False)
        root.addWidget(self.version_list)
        root.addWidget(self.archive_list)

    def refresh_presentation(self) -> None:
        self.refresh()

    # ---- 数据加载 ----

    def refresh(self) -> None:
        try:
            self._total = self._svc.count_entries()
            total_pages = max(1, (self._total + _PAGE_SIZE - 1) // _PAGE_SIZE)
            self._page = min(self._page, total_pages)
            offset = (self._page - 1) * _PAGE_SIZE
            self._rows = self._svc.list_entries_page(None, offset, _PAGE_SIZE)
        except Exception as exc:  # noqa: BLE001 - 界面层兜底，不伪造空成功
            self.table.setRowCount(0)
            self._rows = []
            self.stat_label.setText(self._error_text(f"读取归档失败：{exc}"))
            self._render_detail(None)
            return

        self._render_table()
        self._render_detail(self._selected)

    def _render_table(self) -> None:
        # 重建表格期间屏蔽选择信号，避免程序化清表/插行把当前选中态误清为空。
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for entry in self._rows:
            row = self.table.rowCount()
            self.table.insertRow(row)
            probe = self._probes.get(entry.entry_id)
            values = (
                f"v{entry.version_no or 0}",
                _label(_ARCHIVE_KIND_LABELS, entry.kind),
                _label(_ARCHIVE_STATUS_LABELS, entry.status),
                self._observed_text(probe),
                f"{entry.size} 字节",
                self._path(entry.archive_path),
                self._fingerprint(entry.archive_sha256 or entry.source_sha256),
                _fmt_time(entry.created_at),
            )
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(row, col, item)
        self.table.blockSignals(False)

        # 重建后按既有选中态恢复高亮行。
        if self._selected is not None:
            for idx, entry in enumerate(self._rows):
                if entry.entry_id == self._selected.entry_id:
                    self.table.selectRow(idx)
                    break

        total_pages = max(1, (self._total + _PAGE_SIZE - 1) // _PAGE_SIZE)
        self.page_label.setText(f"第 {self._page} / {total_pages} 页")
        self.prev_btn.setEnabled(self._page > 1)
        self.next_btn.setEnabled(self._page < total_pages)
        self.stat_label.setText(self._stat_line(self._total))

    def _render_detail(self, entry) -> None:
        self.version_list.clear()
        self.archive_list.clear()
        if entry is None:
            self.version_list.addItem("未选择归档条目")
            self.archive_list.addItem("未选择归档条目")
            return
        versions = []
        archives = []
        history_error = False
        if self._history is not None:
            try:
                versions = self._history.list_versions(entry.book_id)
                archives = self._history.list_archive_entries(entry.book_id)
            except Exception:  # noqa: BLE001 - 读取失败明确兜底
                history_error = True
        if history_error:
            self.version_list.addItem(self._error_text("读取失败"))
            self.archive_list.addItem(self._error_text("读取失败"))
            return
        if not versions:
            self.version_list.addItem("暂无版本记录")
        else:
            for v in versions:
                self.version_list.addItem(QListWidgetItem(self._format_version(v)))
        if not archives:
            self.archive_list.addItem("暂无归档副本")
        else:
            for arch in archives:
                self.archive_list.addItem(QListWidgetItem(self._format_archive(arch)))

    # ---- 选中 / 翻页 ----

    def _on_select(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._rows):
            self._selected = None
            self._render_detail(None)
            return
        self._selected = self._rows[row]
        self._render_detail(self._selected)

    def _prev_page(self) -> None:
        if self._page > 1:
            self._page -= 1
            self._selected = None
            self.refresh()

    def _next_page(self) -> None:
        total_pages = max(1, (self._total + _PAGE_SIZE - 1) // _PAGE_SIZE)
        if self._page < total_pages:
            self._page += 1
            self._selected = None
            self.refresh()

    # ---- 按需异步核验（只读，不落库）----

    def _probe_selected_entry(self) -> None:
        if self._selected is None or self._probe is None or self._probing:
            return
        self._run_probe("entry", self._selected.entry_id)

    def _probe_selected_book(self) -> None:
        if self._selected is None or self._probe is None or self._probing:
            return
        self._run_probe("book", self._selected.book_id)

    def _run_probe(self, scope: str, target: str) -> None:
        self._probing = True
        self.probe_entry_btn.setEnabled(False)
        self.probe_book_btn.setEnabled(False)
        if self._probe_runner is not None:
            # 测试注入同步 runner：直接执行并回填。
            try:
                result = self._probe_runner(scope, target)
                self._on_probe_done(scope, target, result, None)
            except Exception as exc:  # noqa: BLE001
                self._on_probe_done(scope, target, None, exc)
            return
        self._worker = _ProbeWorker(self._probe, scope, target)
        self._thread = QThread(self)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._thread.quit)
        self._worker.finished.connect(self._on_probe_done)
        self._thread.start()

    def _on_progress(self, scope: str, target: str, done: int, total: int) -> None:
        # 进度信号经队列连接回到 UI 线程；记录仅本次会话内存，不落库。
        self._last_progress = (done, total)
        self._progress_history.append((scope, done, total))
        if scope == "entry":
            self.progress_label.setText("正在核验本条…")
        else:
            self.progress_label.setText(f"正在核验整本：{done}/{total}")

    def _on_probe_done(self, scope: str, target: str, result, error) -> None:
        self._probing = False
        self._last_progress = None
        self.progress_label.setText("")
        self.probe_entry_btn.setEnabled(True)
        self.probe_book_btn.setEnabled(True)
        if error is not None:
            self.stat_label.setText(self._error_text(f"核验失败：{error}"))
            return
        if scope == "entry":
            if result is not None:
                self._probes[result.entry.entry_id] = result
        else:
            for probe in result or []:
                self._probes[probe.entry.entry_id] = probe
        self._render_table()
        self._render_detail(self._selected)

    # ---- 展示格式化 ----

    def _observed_text(self, probe) -> str:
        if probe is None:
            return "未核验"
        observed = _label(_OBSERVED_LABELS, probe.observed)
        if probe.conflict:
            observed = f"{observed}·冲突"
        return observed

    def _format_version(self, v) -> str:
        parts = [f"大小 {v.size} 字节"]
        if self._pres is not None and self._pres.privacy_enabled:
            parts.append(f"指纹 {self._pres.fingerprint(v.sha256)}")
            parts.append(f"来源 {self._pres.path(v.source_path)}")
            parts.append(f"文件名 {self._pres.file_name(v.original_name)}")
        else:
            parts.append(f"指纹 {_short_sha(v.sha256)}")
            parts.append(f"来源 {v.source_path or '未知'}")
            parts.append(f"文件名 {v.original_name or '未知'}")
        parts.append(_fmt_time(v.created_at))
        return " · ".join(parts)

    def _format_archive(self, entry) -> str:
        status = _label(_ARCHIVE_STATUS_LABELS, entry.status)
        kind = _label(_ARCHIVE_KIND_LABELS, entry.kind)
        parts = [f"[{kind}·{status}]"]
        if entry.version_no:
            parts.append(f"版本 {entry.version_no}")
        parts.append(f"大小 {entry.size} 字节")
        if self._pres is not None and self._pres.privacy_enabled:
            parts.append(f"路径 {self._pres.path(entry.archive_path)}")
            parts.append(f"指纹 {self._pres.fingerprint(entry.archive_sha256 or entry.source_sha256)}")
        else:
            parts.append(f"路径 {entry.archive_path or '未知'}")
            parts.append(f"指纹 {_short_sha(entry.archive_sha256 or entry.source_sha256)}")
        parts.append(_fmt_time(entry.created_at))
        if entry.note:
            parts.append(f"备注 {self._error_text(entry.note)}")
        return " · ".join(parts)

    def _path(self, value: str) -> str:
        if self._pres is not None:
            return self._pres.path(value)
        return value or "未知"

    def _fingerprint(self, value: str) -> str:
        if self._pres is not None:
            return self._pres.fingerprint(value)
        return _short_sha(value)

    def _stat_line(self, count: int) -> str:
        if self._pres is not None:
            return self._pres.stat_line(count)
        return f"共 {count} 条"

    def _error_text(self, detail: str) -> str:
        if self._pres is not None:
            return self._pres.error_text(detail)
        return detail
