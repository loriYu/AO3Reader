"""资料详情页（批次 A4 只读汇总；批次 B5 增加本地编辑入口）。

点击列表条目后展示基础信息汇总；本页展示与编辑请求经信号上交主窗口，
页面本身不直连数据库。字段与取值来自 ``BookDetail``（数据层对齐旧版 ``books`` 表）。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTextEdit,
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
    BookDetail,
    RATING_LABELS,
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
    REL_CHANGED,
    REL_INITIAL,
    REL_OTHER_PATH,
    REL_UNCERTAIN,
    VERSION_STATUS_CURRENT,
    VERSION_STATUS_HISTORICAL,
)
from ...library.tags import parse_tags, tags_to_text
from ...security import Action, Category, Scope
from ..presentation import ENTRY_UNAVAILABLE, is_entry_enabled, is_entry_visible


def _fmt_time(value) -> str:
    if value is None:
        return "—"
    try:
        return value.strftime("%Y-%m-%d %H:%M")
    except (AttributeError, ValueError):
        return str(value)


def _short_sha(sha: str) -> str:
    """指纹短码：仅取前 8 位；空值返回未知占位。"""
    if not sha:
        return "未知"
    return sha[:8]


_VERSION_STATUS_LABELS = {
    VERSION_STATUS_CURRENT: "当前",
    VERSION_STATUS_HISTORICAL: "历史",
}

_RELATION_LABELS = {
    REL_INITIAL: "首次入库",
    REL_CHANGED: "同路径变化",
    REL_OTHER_PATH: "跨路径同内容",
    REL_UNCERTAIN: "待确认",
}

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

# 本次只读检查观察态（区别于数据库历史记录状态）。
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


def _label(mapping: dict[str, str], value: str) -> str:
    return mapping.get(value or "", "未知")


class DetailPage(QWidget):
    """资料详情页；返回请求通过 ``back_requested`` 发出，编辑请求通过 ``edit_requested``。"""

    back_requested = Signal()
    edit_requested = Signal()
    ad_clean_requested = Signal()

    def __init__(self, parent: QWidget | None = None,
                 presentation: object | None = None,
                 preview_service: object | None = None) -> None:
        super().__init__(parent)
        self._detail: BookDetail | None = None
        self._pres = presentation
        self._preview_service = preview_service
        # 版本历史 / 归档副本只读数据（由主窗经只读 HistoryReader 拉取后传入）。
        self._versions: list | None = None
        self._archives: list | None = None
        self._probes: list | None = None
        self._current = None
        self._history_error = False
        self._history_available = True
        self._build_ui()

    def refresh_presentation(self) -> None:
        """隐私模式 / 准入结论变化后由主窗口触发刷新（D6-D）。"""
        self.load_detail(
            self._detail, versions=self._versions, archives=self._archives,
            probes=self._probes, current=self._current,
            history_error=self._history_error,
            history_available=self._history_available,
        )

    def _apply_entry_states(self) -> None:
        if self._pres is None:
            return
        state = self._pres.entry_state(
            action=Action.METADATA_WRITE, category=Category.LOCAL, scope=Scope.SINGLE,
        )
        if state == ENTRY_UNAVAILABLE:
            return
        self.edit_btn.setVisible(is_entry_visible(state))
        self.edit_btn.setEnabled(is_entry_enabled(state))

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        top = QHBoxLayout()
        self.back_btn = QPushButton("返回列表")
        self.back_btn.clicked.connect(self.back_requested.emit)
        top.addWidget(self.back_btn)
        self.edit_btn = QPushButton("编辑信息")
        self.edit_btn.clicked.connect(self.edit_requested.emit)
        top.addWidget(self.edit_btn)
        self.ad_clean_btn = QPushButton("广告清洗")
        self.ad_clean_btn.setToolTip("进入广告诊断与受控清洗页面（只读诊断先行，确认后才写回）")
        self.ad_clean_btn.clicked.connect(self.ad_clean_requested.emit)
        top.addWidget(self.ad_clean_btn)
        self.open_file_btn = QPushButton("打开原文档")
        self.open_file_btn.setToolTip("在系统默认程序中打开本地当前版本文件（只读定位）")
        self.open_file_btn.clicked.connect(self._open_source_file)
        top.addWidget(self.open_file_btn)
        self.open_dir_btn = QPushButton("打开所在目录")
        self.open_dir_btn.setToolTip("在系统文件管理器中打开本地文件所在目录")
        self.open_dir_btn.clicked.connect(self._open_source_dir)
        top.addWidget(self.open_dir_btn)
        top.addStretch(1)
        root.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        form = QFormLayout(body)
        form.setLabelAlignment(Qt.AlignRight)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(8)

        self.title_label = QLabel("（未选择资料）")
        self.title_label.setObjectName("Title")
        form.addRow(self.title_label)

        self.author_label = QLabel("")
        self.series_label = QLabel("")
        self.completion_label = QLabel("")
        self.rating_label = QLabel("")
        self.platform_label = QLabel("")
        self.flags_label = QLabel("")
        self.tags_label = QLabel("")
        self.summary_label = QLabel("")
        self.summary_label.setWordWrap(True)
        self.created_label = QLabel("")
        self.updated_label = QLabel("")

        for row in (
            ("作者", self.author_label),
            ("系列", self.series_label),
            ("完结状态", self.completion_label),
            ("分级", self.rating_label),
            ("来源平台", self.platform_label),
            ("标记", self.flags_label),
            ("标签", self.tags_label),
            ("简介", self.summary_label),
            ("创建时间", self.created_label),
            ("更新时间", self.updated_label),
        ):
            form.addRow(row[0], row[1])

        # ---- 版本历史 / 归档副本只读区块（C-2）----
        self.version_title = QLabel("版本历史")
        self.version_list = QListWidget()
        self.version_list.setObjectName("VersionList")
        self.version_list.setEditTriggers(QListWidget.NoEditTriggers)
        self.version_list.setDragEnabled(False)

        self.archive_title = QLabel("归档副本")
        self.archive_list = QListWidget()
        self.archive_list.setObjectName("ArchiveList")
        self.archive_list.setEditTriggers(QListWidget.NoEditTriggers)
        self.archive_list.setDragEnabled(False)

        # ---- 正文只读预览（本地当前版本 TXT 首尾样例，只读不落库）----
        self.preview_title = QLabel("正文预览")
        self.preview_view = QTextEdit()
        self.preview_view.setObjectName("PreviewView")
        self.preview_view.setReadOnly(True)
        self.preview_view.setMaximumHeight(180)

        form.addRow(self.version_title)
        form.addRow(self.version_list)
        form.addRow(self.archive_title)
        form.addRow(self.archive_list)
        form.addRow(self.preview_title)
        form.addRow(self.preview_view)

        scroll.setWidget(body)
        root.addWidget(scroll, stretch=1)

    def load_detail(
        self,
        detail: BookDetail | None,
        *,
        versions: list | None = None,
        archives: list | None = None,
        probes: list | None = None,
        current=None,
        history_error: bool = False,
        history_available: bool = True,
    ) -> None:
        self._detail = detail
        self._versions = versions
        self._archives = archives
        self._probes = probes
        self._current = current
        self._history_error = bool(history_error)
        self._history_available = bool(history_available)
        if detail is None:
            self.title_label.setText("未找到对应资料")
            for label in (self.author_label, self.series_label, self.completion_label,
                          self.rating_label, self.platform_label, self.flags_label,
                          self.tags_label, self.summary_label, self.created_label,
                          self.updated_label):
                label.setText("—")
            self.open_file_btn.setEnabled(False)
            self.open_dir_btn.setEnabled(False)
            self._render_history()
            self._render_preview(None)
            return
        can_open = self._preview_service is not None and not (
            self._pres is not None and self._pres.privacy_enabled
        )
        self.open_file_btn.setEnabled(can_open)
        self.open_dir_btn.setEnabled(can_open)

        b = detail.base
        if self._pres is not None:
            title = self._pres.title(b.title) or "（未命名）"
            author = self._pres.author(b.author) or "作者待补"
            series = self._pres.series(b.series) or "—"
            platform = self._pres.platform(b.source_platform) or "未知"
            tags = self._pres.tags(b.tags) or "—"
            summary = self._pres.summary(detail.summary) or "（无简介）"
            self.title_label.setText(title)
            self.author_label.setText(author)
            self.series_label.setText(series)
            self.completion_label.setText("—")
            self.rating_label.setText("—")
            self.platform_label.setText(platform)
            self.flags_label.setText("—")
            self.tags_label.setText(tags)
            self.summary_label.setText(summary)
        else:
            self.title_label.setText(b.title or "（未命名）")
            self.author_label.setText(b.author or "作者待补")
            self.series_label.setText(b.series or "—")
            self.completion_label.setText(b.completion or "未知")
            self.rating_label.setText(RATING_LABELS.get(b.rating, "未评"))
            self.platform_label.setText(b.source_platform or "未知")

            flags = []
            if b.confirmed:
                flags.append("已确认")
            if b.needs_confirm:
                flags.append("待确认")
            if b.title_flagged:
                flags.append("书名存疑")
            if b.author_pending:
                flags.append("作者待补")
            if b.body_cleaned:
                flags.append("正文已清洗")
            self.flags_label.setText("、".join(flags) or "无")

            self.tags_label.setText(tags_to_text(parse_tags(b.tags)) or "—")
            self.summary_label.setText(detail.summary or "（无简介）")
        self.created_label.setText(_fmt_time(b.created_at))
        self.updated_label.setText(_fmt_time(b.updated_at))
        self._apply_entry_states()
        self._render_history()
        self._render_preview(detail.base.book_id)

    # ---- 正文只读预览渲染 ----

    def _render_preview(self, book_id: str | None) -> None:
        if self._preview_service is None:
            self.preview_view.setPlainText("正文预览未接入")
            return
        if not book_id:
            self.preview_view.setPlainText("（未选择资料）")
            return
        # 隐私模式：不取回、不渲染任何正文样例 / 路径 / 原始错误，统一隐藏提示；
        # 切换隐私由 refresh_presentation 重载当前详情，先前已显示的正文随之清除。
        if self._pres is not None and self._pres.privacy_enabled:
            self.preview_view.setPlainText(self._pres.preview_hidden())
            return
        result = self._preview_service.preview(book_id)
        if not result.ok:
            self.preview_view.setPlainText(self._pres_error_text(result.note))
            return

        path_text = self._pres.path(result.path) if self._pres is not None else result.path
        lines = [f"来源：{path_text} · {result.note}"]
        if result.head:
            lines.append("—— 开头 ——")
            lines.append(result.head)
        if result.tail:
            lines.append("—— 结尾 ——")
            lines.append(result.tail)
        self.preview_view.setPlainText("\n".join(lines))

    # ---- 本地资料定位与打开（只读定位，不写库、不触云端）----

    def _source_path(self) -> tuple[str, str]:
        """返回 (本地路径, 失败提示)；不可用情形路径为空串。"""
        if self._preview_service is None or self._detail is None:
            return "", "正文预览未接入"
        path = self._preview_service.local_path(self._detail.base.book_id)
        if not path:
            return "", "取不到本地原文档（本地缺失或已归档 / 清理）"
        return path, ""

    def _open_source_file(self) -> None:
        path, note = self._source_path()
        if not path:
            QMessageBox.information(self, "打开原文档", note)
            return
        self._open_local(QUrl.fromLocalFile(path), "打开原文档")

    def _open_source_dir(self) -> None:
        path, note = self._source_path()
        if not path:
            QMessageBox.information(self, "打开所在目录", note)
            return
        self._open_local(QUrl.fromLocalFile(str(Path(path).parent)), "打开所在目录")

    def _open_local(self, url: QUrl, title: str) -> None:
        """校验系统打开返回值；失败 / 抛异常给脱敏提示，不伪报成功。"""
        try:
            opened = QDesktopServices.openUrl(url)
        except Exception:
            QMessageBox.warning(self, title, "系统打开失败，未在外部程序中打开。")
            return
        if not opened:
            QMessageBox.warning(self, title, "系统未能打开该位置（无可用默认程序或被拒绝）。")

    # ---- 版本历史 / 归档副本只读渲染（C-2）----

    def _render_history(self) -> None:
        self.version_list.clear()
        self.archive_list.clear()

        if not self._history_available:
            self.version_list.addItem("历史记录未接入")
            self.archive_list.addItem("历史记录未接入")
            return
        if self._history_error:
            self.version_list.addItem(self._pres_error_text("读取失败"))
            self.archive_list.addItem(self._pres_error_text("读取失败"))
            return

        versions = self._versions or []
        archives = self._archives or []
        probes = self._probes

        if not versions:
            self.version_list.addItem("暂无版本记录")
        else:
            for v in versions:
                self.version_list.addItem(QListWidgetItem(self._format_version(v)))

        if probes is None:
            # 未提供只读核验结果：回退纯记录视图，不伪造“当前检查通过”。
            if not archives:
                self.archive_list.addItem("暂无归档副本")
            else:
                for entry in archives:
                    self.archive_list.addItem(QListWidgetItem(self._format_archive_entry(entry)))
        elif not probes:
            self.archive_list.addItem("暂无归档副本")
        else:
            for probe in probes:
                self.archive_list.addItem(QListWidgetItem(self._format_probe(probe)))

    def _pres_error_text(self, fallback: str) -> str:
        if self._pres is not None:
            return self._pres.error_text(fallback)
        return fallback

    def _format_version(self, v) -> str:
        status_label = _label(_VERSION_STATUS_LABELS, v.status)
        relation_label = _label(_RELATION_LABELS, v.relation)
        parts = [f"[{status_label}·{relation_label}]"]

        parts.append(f"大小 {v.size} 字节")

        if self._pres is not None and self._pres.privacy_enabled:
            parts.append(f"指纹 {self._pres.fingerprint(v.sha256)}")
            parts.append(f"来源 {self._pres.path(v.source_path)}")
            parts.append(f"文件名 {self._pres.file_name(v.original_name)}")
        else:
            parts.append(f"指纹 {_short_sha(v.sha256)}")
            parts.append(f"来源 {v.source_path or '未知'}")
            parts.append(f"文件名 {v.original_name or '未知'}")

        parts.append(_fmt_time(v.created_at))

        if v.parent_version_id:
            parts.append(f"父版本 {_short_sha(v.parent_version_id)}")
        return " · ".join(parts)

    def _format_probe(self, probe) -> str:
        entry = probe.entry
        observed_label = _label(_OBSERVED_LABELS, probe.observed)
        recorded_label = _label(_ARCHIVE_STATUS_LABELS, probe.recorded_status)
        kind_label = _label(_ARCHIVE_KIND_LABELS, entry.kind)
        parts = [f"[{kind_label}·检查:{observed_label}·记录:{recorded_label}]"]

        if entry.version_no:
            parts.append(f"版本 {entry.version_no}")
        size = probe.actual_size if probe.actual_size is not None else entry.size
        parts.append(f"大小 {size} 字节")
        finger = probe.actual_sha256 or entry.archive_sha256 or entry.source_sha256

        if self._pres is not None and self._pres.privacy_enabled:
            parts.append(f"路径 {self._pres.path(entry.archive_path)}")
            parts.append(f"指纹 {self._pres.fingerprint(finger)}")
        else:
            parts.append(f"路径 {entry.archive_path or '未知'}")
            parts.append(f"指纹 {_short_sha(finger)}")

        parts.append(_fmt_time(entry.created_at))
        if probe.detail:
            # 诊断 / 异常详情统一走隐私出口：隐私开启时剥离路径等敏感信息，
            # 隐私关闭时保留原始诊断便于排查（R2 隐私脱敏接线）。
            if self._pres is not None:
                parts.append(self._pres.error_text(probe.detail))
            else:
                parts.append(probe.detail)
        if probe.conflict:
            parts.append("记录与实际冲突")
        if entry.note:
            note = self._pres.error_text(entry.note) if self._pres is not None else entry.note
            parts.append(f"备注 {note}")
        return " · ".join(parts)

    def _format_archive_entry(self, entry) -> str:
        status_label = _label(_ARCHIVE_STATUS_LABELS, entry.status)
        kind_label = _label(_ARCHIVE_KIND_LABELS, entry.kind)
        parts = [f"[{kind_label}·{status_label}]"]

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
            note = self._pres.error_text(entry.note) if self._pres is not None else entry.note
            parts.append(f"备注 {note}")
        return " · ".join(parts)
