"""A26-R2 历史标题标签恢复 · 只读预览与人工确认流程页。

边界（严格保持只读）：
- 只调用 ``TagRecoveryService`` 的只读预览方法；所有勾选 / 排除都只在内存中形成
  本页预览选择，**不写入数据库**、不调用 Writer 确认写回 / 撤销、不触发回填。
- 页面上的“确认”仅表示确认当前预览内容；资料库中的标题 / 作者 / 简介 / 标签
  保持原样，页面醒目标注“尚未写入资料库”。
- 历史版 / 待核实 / 歧义候选只在明细区展示，不可勾选进入当前简介预览；
  被用户排除的标签不出现在该本最终预览中。
- 原简介逐字节保留，拟恢复简介由 ``build_preview_summary`` 在内存拼装，不落库。
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...library import models
from ...library.tag_recovery_service import TagRecoveryService, build_preview_summary
from ...security.redact_ext import redact_extended

# 版本归属 -> 展示文案。
_VERSION_LABELS: dict[str, str] = {
    models.TAG_VERSION_CURRENT: "当前版",
    models.TAG_VERSION_HISTORICAL: "历史版",
    models.TAG_VERSION_UNVERIFIED: "待核实",
}

# 词表分类 -> 展示文案。
_CATEGORY_LABELS: dict[str, str] = {
    models.TAG_CATEGORY_VERSION: "版本",
    models.TAG_CATEGORY_STATUS: "状态",
    models.TAG_CATEGORY_QUALITY: "质量",
    models.TAG_CATEGORY_UNCLASSIFIED: "未分类",
}

# 证据来源 -> 展示文案（当前候选仅来自原始文件名；归档旧名 / 备份快照尚未接入）。
_EVIDENCE_LABELS: dict[str, str] = {
    "original_name": "原始文件名",
}

# 人工确认状态 -> 展示文案。
_REVIEW_LABELS: dict[str, str] = {
    models.TAG_REVIEW_MANUAL: "待人工确认",
}

# 候选明细表头（首列为勾选框，其余为只读文本）。
_CAND_COLUMNS = (
    "勾选", "标签", "版本归属", "分类", "歧义原因",
    "原始文件名", "文件来源", "文件 ID", "确认状态",
)


class TagRecoveryPage(QWidget):
    """历史标题标签恢复只读预览页（单本 / 批次，内存选择，不写库）。"""

    def __init__(
        self,
        recovery_service: TagRecoveryService | None = None,
        presentation: object | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._svc = recovery_service
        self._pres = presentation

        # 内存中的预览状态：book_id -> 预览条目；book_id -> 被排除标签的 casefold 集合。
        self._entries: dict[str, models.TagRecoveryPreview] = {}
        self._excluded: dict[str, set[str]] = {}
        self._current_id: Optional[str] = None

        self._build_ui()
        self.refresh_presentation()

    # ------------------------------------------------------------------ 界面

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        notice = QLabel("只读预览：仅在内存中形成候选选择与拟恢复简介，尚未写入资料库。")
        notice.setObjectName("Stat")
        root.addWidget(notice)

        # 批次 / 单本加载入口。
        controls = QHBoxLayout()
        self.load_batch_btn = QPushButton("加载全部批次预览")
        self.load_batch_btn.clicked.connect(self.load_batch)
        self.book_id_edit = QLineEdit()
        self.book_id_edit.setPlaceholderText("单本 book_id（可选）")
        self.load_single_btn = QPushButton("查看单本")
        self.load_single_btn.clicked.connect(self._load_single_from_input)
        self.clear_btn = QPushButton("清空")
        self.clear_btn.clicked.connect(self._clear)
        controls.addWidget(self.load_batch_btn)
        controls.addWidget(self.book_id_edit, 1)
        controls.addWidget(self.load_single_btn)
        controls.addWidget(self.clear_btn)
        root.addLayout(controls)

        self.summary_label = QLabel("")
        self.summary_label.setObjectName("Stat")
        root.addWidget(self.summary_label)

        splitter = QSplitter(Qt.Horizontal)
        root.addWidget(splitter, stretch=1)

        # 左侧：批次书目列表。
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.book_list = QListWidget()
        self.book_list.setSelectionMode(QListWidget.SingleSelection)
        self.book_list.currentRowChanged.connect(self._on_select_row)
        left_layout.addWidget(self.book_list)
        splitter.addWidget(left)

        # 右侧：详情。
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)

        self.title_label = QLabel("")
        self.author_label = QLabel("")
        self.proposed_tags_label = QLabel("")
        self.title_label.setWordWrap(True)
        self.author_label.setWordWrap(True)
        self.proposed_tags_label.setWordWrap(True)
        right_layout.addWidget(self.title_label)
        right_layout.addWidget(self.author_label)
        right_layout.addWidget(self.proposed_tags_label)

        self.candidates_table = QTableWidget(0, len(_CAND_COLUMNS))
        self.candidates_table.setHorizontalHeaderLabels(_CAND_COLUMNS)
        self.candidates_table.verticalHeader().setVisible(False)
        self.candidates_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.candidates_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.candidates_table.setAlternatingRowColors(True)
        right_layout.addWidget(self.candidates_table, stretch=1)

        right_layout.addWidget(QLabel("原简介（逐字节保留，只读）："))
        self.original_summary_view = QPlainTextEdit()
        self.original_summary_view.setReadOnly(True)
        right_layout.addWidget(self.original_summary_view, stretch=1)

        right_layout.addWidget(QLabel("拟恢复简介（内存预览，尚未写入资料库）："))
        self.proposed_summary_view = QPlainTextEdit()
        self.proposed_summary_view.setReadOnly(True)
        right_layout.addWidget(self.proposed_summary_view, stretch=1)

        self.status_label = QLabel("")
        self.status_label.setObjectName("Stat")
        right_layout.addWidget(self.status_label)

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)

    # ------------------------------------------------------------------ 脱敏

    def _mask(self, value: object) -> str:
        text = redact_extended(value)
        if self._pres is not None and self._pres.privacy_enabled:
            return self._pres.error_text(text) or "—"
        return text

    # ------------------------------------------------------------------ 加载

    def load_batch(self, book_ids: Optional[list[str]] = None) -> None:
        """加载批次只读预览；单本异常记入该本条目，不拖垮整批。"""
        if self._svc is None:
            self.status_label.setText("标签恢复服务未装配。")
            return
        try:
            result = self._svc.preview_batch(book_ids)
        except Exception as exc:  # noqa: BLE001 - 界面兜底，不崩溃
            self.status_label.setText(self._mask(f"批次预览异常：{exc}"))
            return

        self._entries = {e.book_id: e for e in result.entries}
        # 排除选择按 book_id 保留；条目消失的残留排除项一并清理。
        self._excluded = {
            bid: tags for bid, tags in self._excluded.items() if bid in self._entries
        }
        self._refresh_list()
        self.summary_label.setText(
            f"共 {result.total} 本；可预览 {result.ok_count} 本；"
            f"未找到 {result.not_found_count} 本；异常 {result.error_count} 本；"
            f"候选 {result.candidate_count} 条；歧义 {result.ambiguous_count} 条。"
        )
        # 默认选中第一本。
        if self.book_list.count():
            self.book_list.setCurrentRow(0)

    def _load_single_from_input(self) -> None:
        book_id = self.book_id_edit.text().strip()
        if not book_id:
            return
        self.load_single(book_id)

    def load_single(self, book_id: str) -> None:
        """加载单本只读预览（并入当前批次状态，不写库）。"""
        if self._svc is None:
            self.status_label.setText("标签恢复服务未装配。")
            return
        try:
            entry = self._svc.preview_for_book(book_id)
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(self._mask(f"单本预览异常：{exc}"))
            return
        self._entries[entry.book_id] = entry
        self._excluded.setdefault(entry.book_id, set())
        self._refresh_list()
        self._select_book(entry.book_id)

    # ------------------------------------------------------------------ 列表 / 选择

    def _refresh_list(self) -> None:
        self.book_list.blockSignals(True)
        self.book_list.clear()
        for book_id, entry in self._entries.items():
            status_text = {
                models.TAG_PREVIEW_OK: "可预览",
                models.TAG_PREVIEW_NOT_FOUND: "未找到",
                models.TAG_PREVIEW_ERROR: "异常",
            }.get(entry.status, entry.status)
            label = f"{status_text}　{self._mask(entry.title) or book_id}"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, book_id)
            self.book_list.addItem(item)
        self.book_list.blockSignals(False)

    def _on_select_row(self, row: int) -> None:
        item = self.book_list.item(row)
        if item is None:
            return
        self._select_book(item.data(Qt.UserRole))

    def _select_book(self, book_id: str) -> None:
        entry = self._entries.get(book_id)
        if entry is None:
            return
        self._current_id = book_id
        self._render_detail(entry)

    # ------------------------------------------------------------------ 明细渲染

    def _eligible(self, candidate: models.TagCandidate) -> bool:
        """只有当前版且非歧义的候选可勾选进入当前简介预览。"""
        return (
            candidate.version == models.TAG_VERSION_CURRENT
            and not candidate.ambiguous
        )

    def _active_tags(self, entry: models.TagRecoveryPreview) -> list[str]:
        """本页内存生效标签：当前版非歧义候选，剔除用户排除项，保序去重。"""
        excluded = self._excluded.get(entry.book_id, set())
        active: list[str] = []
        seen: set[str] = set()
        for c in entry.candidates:
            if not self._eligible(c):
                continue
            key = c.tag.casefold()
            if key in excluded or key in seen:
                continue
            seen.add(key)
            active.append(c.tag)
        return active

    def _render_detail(self, entry: models.TagRecoveryPreview) -> None:
        self.title_label.setText(f"书名：{self._mask(entry.title) or '—'}")
        self.author_label.setText(f"作者：{self._mask(entry.author) or '—'}")
        # 原简介只对展示文本脱敏；内存条目与库内原简介保持原样，不回写。
        self.original_summary_view.setPlainText(self._mask(entry.original_summary or ""))

        # 候选明细。
        self.candidates_table.blockSignals(True)
        self.candidates_table.setRowCount(0)
        excluded = self._excluded.setdefault(entry.book_id, set())
        for c in entry.candidates:
            row = self.candidates_table.rowCount()
            self.candidates_table.insertRow(row)

            eligible = self._eligible(c)
            checkbox = QCheckBox()
            checkbox.setEnabled(eligible)
            checkbox.setChecked(eligible and c.tag.casefold() not in excluded)
            if eligible:
                checkbox.toggled.connect(
                    lambda checked, tag=c.tag: self._toggle_candidate(entry.book_id, tag, checked)
                )
            self.candidates_table.setCellWidget(row, 0, checkbox)

            values = (
                self._mask(c.tag),
                _VERSION_LABELS.get(c.version, c.version),
                _CATEGORY_LABELS.get(c.category, c.category),
                self._mask(c.ambiguity_reason) if c.ambiguous else "",
                self._mask(c.original_name),
                _EVIDENCE_LABELS.get(c.evidence, c.evidence),
                self._mask(c.file_id),
                _REVIEW_LABELS.get(c.review, c.review),
            )
            for col, value in enumerate(values, start=1):
                item = QTableWidgetItem(str(value))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.candidates_table.setItem(row, col, item)
        self.candidates_table.blockSignals(False)

        self._refresh_preview_views(entry)

        note = entry.version_note or ""
        if entry.status == models.TAG_PREVIEW_ERROR:
            self.status_label.setText(self._mask(f"单本异常：{entry.error}"))
        elif entry.status == models.TAG_PREVIEW_NOT_FOUND:
            self.status_label.setText("未找到对应资料。")
        elif note:
            self.status_label.setText(self._mask(note))
        else:
            self.status_label.setText("")

    def _refresh_preview_views(self, entry: models.TagRecoveryPreview) -> None:
        """统一刷新拟恢复标签列表与拟恢复简介。

        先生成完整的内存预览原始串，再对**展示文本**应用现有脱敏；内存条目、
        候选对象与预览计算结果仍保留原始内容，脱敏文本不反写业务对象或数据库。
        """
        active = self._active_tags(entry)
        original_preview = build_preview_summary(entry.original_summary, active)
        if active:
            self.proposed_tags_label.setText(
                "拟恢复标签：" + self._mask("、".join(active))
            )
        else:
            self.proposed_tags_label.setText("拟恢复标签：（无可进入当前预览的标签）")
        self.proposed_summary_view.setPlainText(self._mask(original_preview))

    # ------------------------------------------------------------------ 勾选 / 排除（仅内存）

    def _toggle_candidate(self, book_id: str, tag: str, checked: bool) -> None:
        excluded = self._excluded.setdefault(book_id, set())
        key = tag.casefold()
        if checked:
            excluded.discard(key)
        else:
            excluded.add(key)
        # 重算当前本内存预览，同步刷新标签列表与拟恢复简介，不写库。
        entry = self._entries.get(book_id)
        if entry is not None:
            self._refresh_preview_views(entry)

    # ------------------------------------------------------------------ 清空 / 钩子

    def _clear(self) -> None:
        self._entries = {}
        self._excluded = {}
        self._current_id = None
        self.title_label.setText("")
        self.author_label.setText("")
        self.proposed_tags_label.setText("")
        self.book_id_edit.clear()
        self.book_list.clear()
        self.candidates_table.setRowCount(0)
        self.original_summary_view.setPlainText("")
        self.proposed_summary_view.setPlainText("")
        self.summary_label.setText("")
        self.status_label.setText("")

    # ---- 对外只读测试钩子（不触发任何写库）----

    def current_entry(self) -> Optional[models.TagRecoveryPreview]:
        return self._entries.get(self._current_id)

    def active_tags_for(self, book_id: str) -> list[str]:
        entry = self._entries.get(book_id)
        return self._active_tags(entry) if entry is not None else []

    def excluded_tags(self, book_id: str) -> set[str]:
        return set(self._excluded.get(book_id, set()))

    def preview_summary_for(self, book_id: str) -> str:
        entry = self._entries.get(book_id)
        if entry is None:
            return ""
        return build_preview_summary(entry.original_summary, self._active_tags(entry))

    def refresh_presentation(self) -> None:
        """隐私模式切换后刷新当前条目（既有页面约定）。"""
        if self._current_id is not None:
            entry = self._entries.get(self._current_id)
            if entry is not None:
                self._render_detail(entry)
