"""A26-R2/R4 历史标题标签恢复 · 只读预览 + 受控回填 / 撤销流程页。

边界：
- 只读预览部分只调用 ``TagRecoveryService`` 的只读方法；勾选 / 排除都先在内存中
  形成本页预览选择，回填前不落库。
- 受控写回部分（R4）复用既有 ``TagRecoveryWriter`` 编排服务，不另造平行写回体系：
  单本 / 批量回填均由页面把**当前内存预览**经 ``writer.capture()`` 生成同一份
  :class:`RecoverySnapshot` 后提交，确认之后不重新生成预览快照替代用户实际确认的
  内容；历史版 / 待核实 / 歧义候选不可回填。
- 页面不直连数据库会话；授权 / 审计 / 屏障 / 事务 / 乐观并发全部由 writer 内部经
  ``ProtectedOperationEntry`` / ``MetadataGateway`` 完成。writer 未装配或准入不可用时，
  回填 / 撤销按钮禁用并明确提示，不伪造执行成功。
- 原简介逐字节保留，标签置于简介第一行；回填 / 撤销结果逐本独立展示，部分成功不
  伪装整批成功，失败不自动重试。
"""

from __future__ import annotations

import json
from typing import Any, Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...library import models
from ...library.models import OP_TAG_RECOVERY
from ...library.tag_recovery_service import TagRecoveryService, build_preview_summary
from ...security import Action, Category, Scope
from ...security.redact_ext import redact_extended
from ..presentation import (
    ENTRY_DISABLED,
    ENTRY_ENABLED,
    ENTRY_HIDDEN,
    ENTRY_UNAVAILABLE,
    is_entry_visible,
)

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

# 证据来源 -> 展示文案（R8 接入归档 / 台账 / 备份 / 改名记录等外部历史来源）。
_EVIDENCE_LABELS: dict[str, str] = {
    "original_name": "原始文件名",
    models.SRC_ARCHIVE_ENTRY: "归档条目",
    models.SRC_ARCHIVE_LEDGER: "历史台账",
    models.SRC_BACKUP_ORIGINAL: "备份原名",
    models.SRC_RENAME_USER: "改名记录",
    models.SRC_RENAME_GAP: "改名缺口",
    models.SRC_RENAME_BRACKET: "括号改名",
    models.SRC_RENAME_ALIGN: "名称对齐",
}

# 关联依据 -> 展示文案（保守口径：冲突 / 未关联不冒充可靠候选）。
_MATCH_LABELS: dict[str, str] = {
    models.MATCH_FINGERPRINT: "指纹一致",
    models.MATCH_PATH_FALLBACK: "路径降级",
    models.MATCH_CONFLICT: "指纹冲突",
    models.MATCH_AUXILIARY: "题名辅助",
    models.MATCH_UNMATCHED: "未关联",
}

# 人工确认状态 -> 展示文案。
_REVIEW_LABELS: dict[str, str] = {
    models.TAG_REVIEW_MANUAL: "待人工确认",
}


def _fmt_time(value: Any) -> str:
    if value is None:
        return "—"
    try:
        return value.strftime("%Y-%m-%d %H:%M")
    except (AttributeError, ValueError):
        return str(value)

# 候选明细表头（首列为勾选框，其余为只读文本）。
_CAND_COLUMNS = (
    "勾选", "标签", "版本归属", "分类", "歧义原因",
    "原始文件名", "文件来源", "记录 ID", "关联依据", "层级", "指纹", "来源定位", "确认状态",
)

# R4 回填结果表头。
_RESULT_COLUMNS = ("资料", "状态", "是否变更", "原因 / 说明")

# R4 历史回填记录表头。
_RECORD_COLUMNS = ("时间", "资料", "变更摘要", "状态", "可撤销")

# R8-R1 候选分组：正常关联 / 历史版本 / 指纹冲突 / 证据不足。未关联记录不进本表，
# 单列在独立未关联证据分组（见 ``unmatched_table``）。
_GROUP_ORDER: tuple[tuple[str, str], ...] = (
    ("current", "当前版可预览"),
    ("historical", "历史版本"),
    ("conflict", "指纹冲突"),
    ("unverified", "证据不足 / 待核实"),
)

# 独立未关联证据分组表头（跨本展示，不归属任何单本；仅供人工核实）。
_UNMATCHED_COLUMNS = (
    "标签", "原始文件名", "来源", "记录 ID", "关联依据", "层级", "指纹", "来源定位",
)


def _group_key(candidate: models.TagCandidate) -> str:
    """候选分组判定（仅展示 / 证据整理，不改变回填、合并或归属行为）。"""
    if candidate.match_basis == models.MATCH_CONFLICT:
        return "conflict"
    if candidate.version == models.TAG_VERSION_HISTORICAL:
        return "historical"
    if candidate.version == models.TAG_VERSION_CURRENT:
        return "current"
    return "unverified"


class TagRecoveryPage(QWidget):
    """历史标题标签恢复只读预览页（单本 / 批次，内存选择，不写库）。"""

    def __init__(
        self,
        recovery_service: TagRecoveryService | None = None,
        presentation: object | None = None,
        writer: Any = None,
        on_recover_single: Callable[[str, list[str], Any], bool] | None = None,
        on_recover_batch: Callable[[dict[str, list[str]], dict[str, Any]], bool] | None = None,
        on_undo: Callable[[str], bool] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._svc = recovery_service
        self._pres = presentation
        # R4 受控写回编排服务（可选）；未注入时页面保持只读，不显示可执行写入口。
        self._writer = writer
        self._on_recover_single = on_recover_single
        self._on_recover_batch = on_recover_batch
        self._on_undo = on_undo

        # 内存中的预览状态：book_id -> 预览条目；book_id -> 被排除标签的 casefold 集合。
        self._entries: dict[str, models.TagRecoveryPreview] = {}
        self._excluded: dict[str, set[str]] = {}
        self._current_id: Optional[str] = None

        # R4 回填结果与历史记录（仅展示层内存缓存，不落库）。
        self._batch_results: list[dict[str, Any]] = []
        self._records: list[Any] = []

        self._build_ui()
        self.refresh_presentation()

    # ------------------------------------------------------------------ 界面

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        self.notice = QLabel("只读预览：仅在内存中形成候选选择与拟恢复简介，尚未写入资料库。")
        self.notice.setObjectName("Stat")
        root.addWidget(self.notice)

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

        # R8-R1 独立未关联证据分组：对库内所有书都未可靠关联的外部记录，
        # 不归属任何单本，单列展示来源 / 依据 / 层级 / 定位，仅供人工核实。
        right_layout.addWidget(QLabel("未关联历史来源（不归属任何单本，待人工核实）："))
        self.unmatched_table = QTableWidget(0, len(_UNMATCHED_COLUMNS))
        self.unmatched_table.setHorizontalHeaderLabels(_UNMATCHED_COLUMNS)
        self.unmatched_table.verticalHeader().setVisible(False)
        self.unmatched_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.unmatched_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.unmatched_table.setAlternatingRowColors(True)
        right_layout.addWidget(self.unmatched_table, stretch=1)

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

        # R4 受控回填操作行（writer 未装配时禁用）。
        action_row = QHBoxLayout()
        self.apply_single_btn = QPushButton("确认回填本")
        self.apply_single_btn.clicked.connect(self._on_apply_single)
        self.apply_batch_btn = QPushButton("批量回填所选")
        self.apply_batch_btn.clicked.connect(self._on_apply_batch)
        self.refresh_records_btn = QPushButton("刷新回填记录")
        self.refresh_records_btn.clicked.connect(self._refresh_records)
        action_row.addWidget(self.apply_single_btn)
        action_row.addWidget(self.apply_batch_btn)
        action_row.addStretch(1)
        action_row.addWidget(self.refresh_records_btn)
        root.addLayout(action_row)

        # R4 回填结果表：逐本展示成功 / 跳过 / 冲突 / 拒绝 / 失败。
        root.addWidget(QLabel("回填结果（逐本独立，部分成功不代表整批成功）："))
        self.result_table = QTableWidget(0, len(_RESULT_COLUMNS))
        self.result_table.setHorizontalHeaderLabels(_RESULT_COLUMNS)
        self.result_table.verticalHeader().setVisible(False)
        self.result_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.result_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.result_table.setAlternatingRowColors(True)
        root.addWidget(self.result_table, stretch=1)

        # R4 历史回填记录区。
        root.addWidget(QLabel("历史回填记录："))
        self.records_table = QTableWidget(0, len(_RECORD_COLUMNS))
        self.records_table.setHorizontalHeaderLabels(_RECORD_COLUMNS)
        self.records_table.verticalHeader().setVisible(False)
        self.records_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.records_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.records_table.setAlternatingRowColors(True)
        root.addWidget(self.records_table, stretch=1)
        self.undo_btn = QPushButton("撤销选中记录")
        self.undo_btn.clicked.connect(self._on_undo_record)
        root.addWidget(self.undo_btn)

        self._apply_action_states()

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

    def _append_candidate_row(self, book_id: str, c: models.TagCandidate,
                              excluded: set[str]) -> None:
        """向候选表追加一条候选明细行（勾选框 + 11 列证据字段）。"""
        row = self.candidates_table.rowCount()
        self.candidates_table.insertRow(row)

        eligible = self._eligible(c)
        checkbox = QCheckBox()
        checkbox.setEnabled(eligible)
        checkbox.setChecked(eligible and c.tag.casefold() not in excluded)
        if eligible:
            checkbox.toggled.connect(
                lambda checked, tag=c.tag: self._toggle_candidate(book_id, tag, checked)
            )
        self.candidates_table.setCellWidget(row, 0, checkbox)

        record_id = c.source_record_id or c.file_id
        fp = c.source_sha256 or ""
        fp_view = (fp[:8] + "…") if len(fp) > 8 else fp
        basis_view = _MATCH_LABELS.get(c.match_basis, c.match_basis) if c.match_basis else ""
        level_view = c.source_level or "—"
        locator_view = c.source_locator or "—"
        values = (
            self._mask(c.tag),
            _VERSION_LABELS.get(c.version, c.version),
            _CATEGORY_LABELS.get(c.category, c.category),
            self._mask(c.ambiguity_reason) if c.ambiguous else "",
            self._mask(c.original_name),
            _EVIDENCE_LABELS.get(c.evidence, c.evidence),
            self._mask(record_id),
            basis_view,
            level_view,
            self._mask(fp_view),
            self._mask(locator_view),
            _REVIEW_LABELS.get(c.review, c.review),
        )
        for col, value in enumerate(values, start=1):
            item = QTableWidgetItem(str(value))
            item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            self.candidates_table.setItem(row, col, item)

    def _refresh_unmatched(self) -> None:
        """填充独立未关联证据分组；服务不可用或读取异常时清空，不抛断页面。"""
        self.unmatched_table.setRowCount(0)
        if self._svc is None:
            return
        try:
            unmatched = self._svc.legacy_unmatched()
        except Exception:  # noqa: BLE001 - 展示兜底，未关联明细缺失不影响已加载明细
            return
        for c in unmatched:
            row = self.unmatched_table.rowCount()
            self.unmatched_table.insertRow(row)
            fp = c.source_sha256 or ""
            fp_view = (fp[:8] + "…") if len(fp) > 8 else fp
            values = (
                self._mask(c.tag),
                self._mask(c.original_name),
                _EVIDENCE_LABELS.get(c.evidence, c.evidence),
                self._mask(c.source_record_id or c.file_id),
                _MATCH_LABELS.get(c.match_basis, c.match_basis),
                c.source_level or "—",
                self._mask(fp_view),
                self._mask(c.source_locator),
            )
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.unmatched_table.setItem(row, col, item)

    def _render_detail(self, entry: models.TagRecoveryPreview) -> None:
        self.title_label.setText(f"书名：{self._mask(entry.title) or '—'}")
        self.author_label.setText(f"作者：{self._mask(entry.author) or '—'}")
        # 原简介只对展示文本脱敏；内存条目与库内原简介保持原样，不回写。
        self.original_summary_view.setPlainText(self._mask(entry.original_summary or ""))

        # 候选明细：按 当前版 / 历史版 / 冲突 / 待核实 分组展示，每组前插分组标题行。
        self.candidates_table.blockSignals(True)
        self.candidates_table.setRowCount(0)
        excluded = self._excluded.setdefault(entry.book_id, set())
        grouped: dict[str, list[models.TagCandidate]] = {key: [] for key, _ in _GROUP_ORDER}
        for c in entry.candidates:
            grouped[_group_key(c)].append(c)
        for group_key, group_label in _GROUP_ORDER:
            bucket = grouped[group_key]
            if not bucket:
                continue
            head_row = self.candidates_table.rowCount()
            self.candidates_table.insertRow(head_row)
            self.candidates_table.setSpan(head_row, 0, 1, len(_CAND_COLUMNS))
            head_item = QTableWidgetItem(self._mask(group_label))
            head_item.setFlags(head_item.flags() & ~Qt.ItemIsEditable)
            self.candidates_table.setItem(head_row, 0, head_item)
            for c in bucket:
                self._append_candidate_row(entry.book_id, c, excluded)
        self.candidates_table.blockSignals(False)

        self._refresh_unmatched()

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

    # ------------------------------------------------------------------ R4 受控回填 / 撤销

    def _entry_writable(self) -> bool:
        return self._writer is not None

    def _action_state(self) -> str:
        if self._pres is None:
            return ENTRY_UNAVAILABLE
        try:
            return self._pres.entry_state(
                action=Action.METADATA_WRITE, category=Category.LOCAL, scope=Scope.SINGLE,
            )
        except Exception:  # noqa: BLE001 - 上下文异常 fail-closed，不按允许处理
            return ENTRY_DISABLED

    def _action_allowed(self) -> bool:
        """执行前准入判定：仅 Writer 已装配且准入明确允许（enabled）才放行。

        unavailable（闸门未装配）/ disabled（受控或决策不可取得）/ hidden（拒绝）
        一律不可操作；不把 unavailable 当作允许，也不通过 isolated_test / legacy 绕过。
        """
        return self._entry_writable() and self._action_state() == ENTRY_ENABLED

    def _apply_action_states(self) -> None:
        """按 Writer 装配情况与准入结论启用 / 禁用、可见性回填、撤销入口。"""
        writable = self._entry_writable()
        state = self._action_state()
        enabled = writable and state == ENTRY_ENABLED
        visible = is_entry_visible(state)
        for btn in (self.apply_single_btn, self.apply_batch_btn, self.undo_btn):
            btn.setEnabled(enabled)
            btn.setVisible(visible)
        if not writable:
            self.notice.setText("只读预览：未装配受控写回服务，回填 / 撤销不可用。")
        elif state == ENTRY_HIDDEN:
            self.notice.setText("受控写回被准入策略拒绝，回填 / 撤销不可用。")
        elif state == ENTRY_ENABLED:
            self.notice.setText("受控写回已装配：确认后标签置于简介首行，原简介逐字节保留。")
        else:
            self.notice.setText("受控写回当前不可用（准入未通过或闸门未装配）；仅提供只读预览。")

    @staticmethod
    def _outcome_label(outcome: str) -> str:
        return {
            "success": "成功",
            "denied": "拒绝",
            "failed": "失败",
            "uncertain": "存疑",
        }.get(outcome, outcome)

    def _render_single_result(self, book_id: str, ok: bool, outcome: str,
                              reason: str, changed: bool) -> None:
        self._batch_results = [{
            "book_id": book_id, "ok": ok, "outcome": outcome,
            "reason": reason, "changed": bool(changed),
        }]
        self.result_table.setRowCount(0)
        self._append_result_row(self._batch_results[0])

    def _render_batch_results(self, results: list[dict[str, Any]]) -> None:
        self._batch_results = list(results)
        self.result_table.setRowCount(0)
        for item in self._batch_results:
            self._append_result_row(item)

    def _append_result_row(self, item: dict[str, Any]) -> None:
        row = self.result_table.rowCount()
        self.result_table.insertRow(row)
        outcome = item.get("outcome", "")
        values = (
            self._mask(item.get("book_id", "")),
            self._outcome_label(outcome),
            "是" if item.get("changed") else "否",
            self._mask(item.get("reason") or ""),
        )
        for col, value in enumerate(values):
            cell = QTableWidgetItem(str(value))
            cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
            self.result_table.setItem(row, col, cell)

    def _collect_batch_targets(self) -> tuple[dict[str, list[str]], dict[str, Any], list[str]]:
        """收集可回填本：choices 标签、scope 各自快照、汇总确认文案。

        每本快照都由当前内存预览经 ``writer.capture`` 生成；capture 失败的本不进入
        批量范围，不补查数据库时间。
        """
        choices: dict[str, list[str]] = {}
        scope: dict[str, Any] = {}
        lines: list[str] = []
        for book_id, entry in self._entries.items():
            if entry.status != models.TAG_PREVIEW_OK:
                continue
            tags = self._active_tags(entry)
            if not tags:
                continue
            snap = self._writer.capture(entry)
            if snap is None:
                continue
            choices[book_id] = tags
            scope[book_id] = snap
            lines.append(f"{book_id}：【{'、'.join(tags)}】")
        return choices, scope, lines

    def _on_apply_single(self) -> None:
        if not self._entry_writable():
            QMessageBox.information(self, "不可用", "受控写回服务未装配，无法回填。")
            return
        if not self._action_allowed():
            QMessageBox.information(self, "不可用", "受控写回当前不可用（准入未通过或闸门未装配），无法回填。")
            return
        entry = self.current_entry()
        if entry is None or entry.status != models.TAG_PREVIEW_OK:
            QMessageBox.information(self, "无可回填资料", "当前没有可预览的资料。")
            return
        tags = self._active_tags(entry)
        if not tags:
            QMessageBox.information(self, "无可回填标签", "当前未勾选任何可进入预览的标签。")
            return
        # 快照来自用户当前看到的这份内存预览；不在确认后重新预览替代。
        snap = self._writer.capture(entry)
        if snap is None:
            QMessageBox.warning(self, "快照无效", "无法基于当前预览生成有效快照，请重新预览后再确认。")
            return
        proposed = self.preview_summary_for(entry.book_id)
        confirm = QMessageBox.question(
            self, "确认回填",
            f"将把标签【{'、'.join(tags)}】置于简介第一行；原简介将逐字节保留。\n\n"
            f"原简介：\n{entry.original_summary or '（空）'}\n\n"
            f"回填后简介：\n{proposed}\n\n确认提交本次回填？",
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return  # 取消确认：不调用写回入口，不产生任何写入。
        if self._on_recover_single is not None:
            accepted = self._on_recover_single(entry.book_id, tags, snap)
            self.status_label.setText("已提交受控回填请求。" if accepted else "授权链路未受理本次回填。")
            self._refresh_records()
            return
        res = self._writer.apply_recovery(entry.book_id, tags, snapshot=snap)
        self._render_single_result(
            entry.book_id, res.ok, res.outcome.value, res.reason,
            bool(res.payload and res.payload.get("changed")),
        )
        self.status_label.setText(self._mask(res.reason) if not res.ok else "回填成功。")
        self._refresh_records()
        self._refresh_current_after_write()

    def _on_apply_batch(self) -> None:
        if not self._entry_writable():
            QMessageBox.information(self, "不可用", "受控写回服务未装配，无法批量回填。")
            return
        if not self._action_allowed():
            QMessageBox.information(self, "不可用", "受控写回当前不可用（准入未通过或闸门未装配），无法批量回填。")
            return
        choices, scope, lines = self._collect_batch_targets()
        if not choices:
            QMessageBox.information(self, "无可批量回填资料", "当前没有勾选了可回填标签的资料。")
            return
        confirm = QMessageBox.question(
            self, "确认批量回填",
            "将逐本确认下列资料回填；每本使用各自预览快照，部分失败不影响其余，失败不自动重试。\n\n"
            + "\n".join(lines) + "\n\n确认提交批量回填？",
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        if self._on_recover_batch is not None:
            accepted = self._on_recover_batch(choices, scope)
            self.status_label.setText("已提交批量回填请求。" if accepted else "授权链路未受理本次批量回填。")
            self._refresh_records()
            return
        results = self._writer.apply_batch(choices, scope=scope)
        self._render_batch_results(results)
        ok = sum(1 for r in results if r["ok"])
        self.status_label.setText(f"批量回填完成：成功 {ok}/{len(results)}（其余见结果表）。")
        self._refresh_records()
        self._refresh_current_after_write()

    @staticmethod
    def _record_before(rec: Any) -> str:
        try:
            data = json.loads(rec.field_changes) if rec.field_changes else {}
            summary = data.get("summary") or {}
            before = summary.get("before")
            return "" if before is None else str(before)
        except json.JSONDecodeError:
            return ""

    def _refresh_records(self) -> None:
        if not self._entry_writable():
            self._records = []
            self._render_records()
            return
        try:
            self._records = [
                rec for rec in self._writer.list_records()
                if rec.op_type == OP_TAG_RECOVERY
            ]
        except Exception as exc:  # noqa: BLE001 - 界面兜底，不崩溃
            self._records = []
            self.status_label.setText(self._mask(f"读取回填记录失败：{exc}"))
        self._render_records()

    def _render_records(self) -> None:
        self.records_table.setRowCount(0)
        for rec in self._records:
            row = self.records_table.rowCount()
            self.records_table.insertRow(row)
            undo_state = "已撤销" if rec.undone_at is not None else ("可撤销" if rec.can_undo else "—")
            label = self._mask(rec.title or rec.book_id)
            summary = self._record_before(rec)
            values = (
                _fmt_time(rec.created_at),
                label,
                self._mask(summary),
                rec.status,
                undo_state,
            )
            for col, value in enumerate(values):
                cell = QTableWidgetItem(str(value))
                cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                self.records_table.setItem(row, col, cell)

    def _selected_record(self) -> Any:
        row = self.records_table.currentRow()
        if row < 0 or row >= len(self._records):
            return None
        return self._records[row]

    def _on_undo_record(self) -> None:
        if not self._entry_writable():
            QMessageBox.information(self, "不可用", "受控写回服务未装配，无法撤销。")
            return
        if not self._action_allowed():
            QMessageBox.information(self, "不可用", "受控写回当前不可用（准入未通过或闸门未装配），无法撤销。")
            return
        rec = self._selected_record()
        if rec is None:
            return
        if not rec.can_undo:
            QMessageBox.information(self, "不可撤销", "该记录已撤销或不是成功的本地修改。")
            return
        before = self._record_before(rec)
        confirm = QMessageBox.question(
            self, "确认撤销",
            f"撤销《{self._mask(rec.title or rec.book_id)}》的本次标签回填？\n"
            f"恢复后简介：\n{before or '（空）'}",
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        if self._on_undo is not None:
            accepted = self._on_undo(rec.op_id)
            self.status_label.setText("已提交撤销请求。" if accepted else "授权链路未受理本次撤销。")
            self._refresh_records()
            return
        res = self._writer.undo(rec.op_id)
        if res.ok:
            QMessageBox.information(self, "已撤销", "资料已恢复到回填前的简介。")
            self.status_label.setText("撤销成功。")
        else:
            detail = res.reason or "未知原因"
            QMessageBox.warning(self, "撤销失败", self._mask(detail))
            self.status_label.setText(self._mask(detail))
        self._refresh_records()
        self._refresh_current_after_write()

    def _refresh_current_after_write(self) -> None:
        """回填 / 撤销后重新只读加载当前本，展示库内最新简介，不重新生成回填快照。"""
        if self._current_id is None or self._svc is None:
            return
        try:
            entry = self._svc.preview_for_book(self._current_id)
            self._entries[entry.book_id] = entry
            self._render_detail(entry)
        except Exception:  # noqa: BLE001 - 展示刷新失败不影响已落库结果
            return

    # ------------------------------------------------------------------ 清空 / 钩子

    def _clear(self) -> None:
        self._entries = {}
        self._excluded = {}
        self._current_id = None
        self._batch_results = []
        self._records = []
        self.title_label.setText("")
        self.author_label.setText("")
        self.proposed_tags_label.setText("")
        self.book_id_edit.clear()
        self.book_list.clear()
        self.candidates_table.setRowCount(0)
        self.unmatched_table.setRowCount(0)
        self.original_summary_view.setPlainText("")
        self.proposed_summary_view.setPlainText("")
        self.result_table.setRowCount(0)
        self.records_table.setRowCount(0)
        self.summary_label.setText("")
        self.status_label.setText("")
        self._apply_action_states()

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
        """隐私模式 / 准入结论变化后刷新当前条目与记录（既有页面约定）。"""
        if self._current_id is not None:
            entry = self._entries.get(self._current_id)
            if entry is not None:
                self._render_detail(entry)
        self._render_records()
        self._apply_action_states()

    # ---- 对外测试钩子（只读，不触发任何写库）----

    def has_writer(self) -> bool:
        return self._writer is not None

    def batch_results(self) -> list[dict[str, Any]]:
        return list(self._batch_results)

    def recovery_records(self) -> list[Any]:
        return list(self._records)

    def unmatched_candidates(self) -> tuple[models.TagCandidate, ...]:
        """独立未关联证据分组的只读明细（不归属任何单本，仅供人工核实）。"""
        if self._svc is None:
            return ()
        try:
            return self._svc.legacy_unmatched()
        except Exception:  # noqa: BLE001
            return ()
