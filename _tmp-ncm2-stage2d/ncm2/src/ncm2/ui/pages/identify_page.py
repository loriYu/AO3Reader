"""B2-b/2：识别命名 / 简介重提取 / 完结扫描受控整理页。

把 B2-b/1 纯引擎、B2-b/2 服务层接入真实 Qt 闭环：

- **识别命名**：三作用域（当前勾选 / 全部符合条件 / 单个资料包）只读建议，逐本展示
  原值 / 建议值 / 来源 / 置信度 / 风险 / 原因，支持逐本勾选、人工编辑建议值；
- **简介重提取**：展示旧简介 / 新候选 / 四态判定（changed / same / empty / still_ad）
  与广告诊断命中原因；空、相同、仍含广告的候选不进入可回填范围；
- **完结扫描**：只读扫描建议，展示原状态 / 建议状态 / 原因，确认后经受控回写，
  可把仍需进一步处理的资料送入既有待整理流程。

安全口径（沿用既有页面约定）：
- 扫描 / 预览只读，不落库、不改原始正文或简介；
- 实际写回一律走注入的 IdentifyService / CompletionBatchService / PendingService，
  其内部复用既有 writer、准入、审计、乐观并发与来源指纹复核链路；页面不另建写入通道；
- 服务未注入时保持只读空态，不挂载可执行写入口；
- 隐私模式经 PresentationController 脱敏，不旁路原文 / 路径 / 指纹。
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...library import models, tags as tags_mod
from ...library.ingest import intro_clean

#: 识别命名作用域选项。
_SCOPE_OPTIONS = (
    ("全部符合条件资料", "all"),
    ("当前勾选资料", "selected"),
    ("单个资料包", "package"),
)

#: 简介候选状态展示文案。
_STATUS_LABELS: dict[str, str] = {
    intro_clean.JUDGE_CHANGED: "可回填",
    intro_clean.JUDGE_SAME: "与当前相同",
    intro_clean.JUDGE_EMPTY: "空候选",
    intro_clean.JUDGE_STILL_AD: "仍含广告",
}

#: 识别命名表列。
_IDENT_COLUMNS = ("勾选", "书名（原）", "建议书名", "作者（原）", "建议作者",
                  "来源", "置信度", "风险", "原因")
#: 简介表列。
_SUMMARY_COLUMNS = ("勾选", "原简介", "新候选简介", "状态", "原因", "来源指纹")
#: 完结扫描表列。
_COMPL_COLUMNS = ("勾选", "资料", "原状态", "建议状态", "原因", "目标状态")
#: 标签 / 平台表列。
_META_COLUMNS = ("勾选", "资料", "旧标签", "新标签候选", "旧平台", "新平台候选",
                 "状态", "原因", "指纹")

#: 标签 / 平台候选状态展示文案。
_META_STATUS_LABELS = {
    "changed": "可回填",
    "same": "与当前相同",
    "empty": "空候选",
    "protected": "已有值受保护",
}

#: 可进入回填白名单的候选状态。
_META_ELIGIBLE = {"changed", "protected"}

_ACTOR = "ui-local"


def _outcome_label(outcome: str) -> str:
    return {
        "success": "成功",
        "skipped": "跳过",
        "denied": "拒绝",
        "failed": "失败",
    }.get(outcome, outcome)


class IdentifyPage(QWidget):
    """识别 / 简介 / 完结扫描受控整理页；数据全部来自注入的真实服务。"""

    def __init__(
        self,
        identify_service: Any = None,
        completion_batch: Any = None,
        pending_service: Any = None,
        presentation: object | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._svc = identify_service
        self._batch = completion_batch
        self._pending = pending_service
        self._pres = presentation

        # 只读建议缓存（book_id -> 建议对象），只收录从真实服务重读的条目。
        self._ident: dict[str, Any] = {}
        self._summaries: dict[str, Any] = {}
        self._completions: dict[str, Any] = {}
        self._tags: dict[str, Any] = {}
        self._platforms: dict[str, Any] = {}
        # 标签 / 平台已确认预览的白名单快照（分开存，便于各自受控写回）。
        self._meta_tag_scope: dict[str, Any] | None = None
        self._meta_plat_scope: dict[str, Any] | None = None
        self._meta_selected: set[str] | None = None
        # 完结扫描勾选集合在刷新 / 回读时保留，避免回写后选择被清空。
        self._compl_selected: set[str] = set()
        # 回写后逐本更新的最新完结状态（缓存建议仍保留，避免重扫把已确认条目滤掉）。
        self._compl_state: dict[str, str] = {}

        # 已确认预览的固化快照；表单 / 取值改动即作废，要求重新预览。
        self._ident_preview: dict[str, str] | None = None
        self._ident_preview_draft: dict[str, dict[str, str]] | None = None
        self._summary_preview: dict[str, Any] | None = None
        self._summary_preview_draft: dict[str, str] | None = None

        self._results: list[dict[str, Any]] = []

        self._build_ui()
        self._refresh_action_states()

    # ------------------------------------------------------------------ 界面

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        self.notice = QLabel("只读建议：扫描与预览不会修改原始资料；确认后才受控写回。")
        self.notice.setObjectName("Stat")
        root.addWidget(self.notice)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, stretch=1)

        self._build_ident_tab()
        self._build_summary_tab()
        self._build_completion_tab()
        self._build_meta_tab()

        root.addWidget(QLabel("执行结果（逐本独立，部分失败不代表整批成功）："))
        self.result_table = QTableWidget(0, 4)
        self.result_table.setHorizontalHeaderLabels(("资料", "结果", "变更", "原因 / 说明"))
        self.result_table.verticalHeader().setVisible(False)
        self.result_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.result_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.result_table.setAlternatingRowColors(True)
        root.addWidget(self.result_table)

    def _scope_row(self, parent: QWidget) -> QHBoxLayout:
        bar = QHBoxLayout()
        self.scope_combo = QComboBox()
        for label, value in _SCOPE_OPTIONS:
            self.scope_combo.addItem(label, value)
        self.scope_combo.currentIndexChanged.connect(self._on_scope_changed)
        self.package_edit = QLineEdit()
        self.package_edit.setPlaceholderText("单个资料包根目录路径（可选）")
        self.package_edit.setVisible(False)
        self.read_btn = QPushButton("读取识别建议")
        self.read_btn.clicked.connect(self._on_read_ident)
        bar.addWidget(self.scope_combo)
        bar.addWidget(self.package_edit, 1)
        bar.addWidget(self.read_btn)
        bar.addStretch(1)
        parent.layout().addLayout(bar)
        return bar

    def _build_ident_tab(self) -> None:
        page = QWidget()
        page.setLayout(QVBoxLayout(page))
        self._scope_row(page)

        self.ident_table = QTableWidget(0, len(_IDENT_COLUMNS))
        self.ident_table.setHorizontalHeaderLabels(_IDENT_COLUMNS)
        self.ident_table.verticalHeader().setVisible(False)
        self.ident_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.ident_table.setAlternatingRowColors(True)
        page.layout().addWidget(self.ident_table, stretch=1)

        actions = QHBoxLayout()
        self.ident_preview_btn = QPushButton("预览所选")
        self.ident_preview_btn.clicked.connect(self._on_ident_preview)
        self.ident_apply_btn = QPushButton("应用所选")
        self.ident_apply_btn.clicked.connect(self._on_ident_apply)
        actions.addWidget(self.ident_preview_btn)
        actions.addWidget(self.ident_apply_btn)
        actions.addStretch(1)
        page.layout().addLayout(actions)
        self.tabs.addTab(page, "识别命名")

    def _build_summary_tab(self) -> None:
        page = QWidget()
        page.setLayout(QVBoxLayout(page))
        bar = QHBoxLayout()
        self.summary_read_btn = QPushButton("提取简介候选")
        self.summary_read_btn.clicked.connect(self._on_read_summaries)
        bar.addWidget(self.summary_read_btn)
        bar.addStretch(1)
        page.layout().addLayout(bar)

        self.summary_table = QTableWidget(0, len(_SUMMARY_COLUMNS))
        self.summary_table.setHorizontalHeaderLabels(_SUMMARY_COLUMNS)
        self.summary_table.verticalHeader().setVisible(False)
        self.summary_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.summary_table.setAlternatingRowColors(True)
        page.layout().addWidget(self.summary_table, stretch=1)

        actions = QHBoxLayout()
        self.summary_preview_btn = QPushButton("预览所选")
        self.summary_preview_btn.clicked.connect(self._on_summary_preview)
        self.summary_apply_btn = QPushButton("回填所选")
        self.summary_apply_btn.clicked.connect(self._on_summary_apply)
        actions.addWidget(self.summary_preview_btn)
        actions.addWidget(self.summary_apply_btn)
        actions.addStretch(1)
        page.layout().addLayout(actions)
        self.tabs.addTab(page, "简介重提取")

    def _build_completion_tab(self) -> None:
        page = QWidget()
        page.setLayout(QVBoxLayout(page))
        bar = QHBoxLayout()
        self.compl_scope_combo = QComboBox()
        self.compl_scope_combo.addItem("全部符合条件资料", "all")
        self.compl_scope_combo.addItem("当前勾选资料", "selected")
        self.compl_read_btn = QPushButton("只读扫描")
        self.compl_read_btn.clicked.connect(self._on_read_completions)
        bar.addWidget(self.compl_scope_combo)
        bar.addWidget(self.compl_read_btn)
        bar.addStretch(1)
        page.layout().addLayout(bar)

        self.compl_table = QTableWidget(0, len(_COMPL_COLUMNS))
        self.compl_table.setHorizontalHeaderLabels(_COMPL_COLUMNS)
        self.compl_table.verticalHeader().setVisible(False)
        self.compl_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.compl_table.setAlternatingRowColors(True)
        page.layout().addWidget(self.compl_table, stretch=1)

        actions = QHBoxLayout()
        self.compl_apply_btn = QPushButton("应用完结状态")
        self.compl_apply_btn.clicked.connect(self._on_compl_apply)
        self.compl_pending_btn = QPushButton("送入待整理")
        self.compl_pending_btn.clicked.connect(self._on_compl_pending)
        actions.addWidget(self.compl_apply_btn)
        actions.addWidget(self.compl_pending_btn)
        actions.addStretch(1)
        page.layout().addLayout(actions)
        self.tabs.addTab(page, "完结扫描")

    def _build_meta_tab(self) -> None:
        page = QWidget()
        page.setLayout(QVBoxLayout(page))
        bar = QHBoxLayout()
        self.meta_read_btn = QPushButton("读取标签 / 平台候选")
        self.meta_read_btn.clicked.connect(self._on_read_meta)
        self.meta_override_check = QCheckBox("允许覆盖已有非空标签 / 平台")
        bar.addWidget(self.meta_read_btn)
        bar.addWidget(self.meta_override_check)
        bar.addStretch(1)
        page.layout().addLayout(bar)

        self.meta_table = QTableWidget(0, len(_META_COLUMNS))
        self.meta_table.setHorizontalHeaderLabels(_META_COLUMNS)
        self.meta_table.verticalHeader().setVisible(False)
        self.meta_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.meta_table.setAlternatingRowColors(True)
        page.layout().addWidget(self.meta_table, stretch=1)

        actions = QHBoxLayout()
        self.meta_preview_btn = QPushButton("预览所选")
        self.meta_preview_btn.clicked.connect(self._on_meta_preview)
        self.meta_apply_btn = QPushButton("回填所选")
        self.meta_apply_btn.clicked.connect(self._on_meta_apply)
        actions.addWidget(self.meta_preview_btn)
        actions.addWidget(self.meta_apply_btn)
        actions.addStretch(1)
        page.layout().addLayout(actions)
        self.tabs.addTab(page, "标签 / 平台")

    # ------------------------------------------------------------------ 脱敏 / 准入

    def _mask(self, value: object) -> str:
        text = str(value or "")
        if self._pres is not None and self._pres.privacy_enabled:
            return self._pres.error_text(text) or "—"
        return text

    def _mask_title(self, value: object) -> str:
        text = str(value or "")
        if self._pres is not None and self._pres.privacy_enabled:
            return self._pres.title(text)
        return text

    def _mask_author(self, value: object) -> str:
        text = str(value or "")
        if self._pres is not None and self._pres.privacy_enabled:
            return self._pres.author(text)
        return text

    def _mask_summary(self, value: object) -> str:
        text = str(value or "")
        if self._pres is not None and self._pres.privacy_enabled:
            return self._pres.summary(text)
        return text

    def _privacy(self) -> bool:
        return self._pres is not None and self._pres.privacy_enabled

    def _entry_writable(self) -> bool:
        return self._svc is not None or self._batch is not None

    def _refresh_action_states(self) -> None:
        writable = self._entry_writable()
        for btn in (self.ident_preview_btn, self.ident_apply_btn,
                    self.summary_preview_btn, self.summary_apply_btn,
                    self.compl_apply_btn, self.compl_pending_btn):
            btn.setEnabled(writable)
        if not writable:
            self.notice.setText("识别 / 整理服务未装配：仅提供只读空态，写回不可用。")

    # ------------------------------------------------------------------ 识别命名

    def _on_scope_changed(self) -> None:
        scope = self.scope_combo.currentData()
        self.package_edit.setVisible(scope == "package")

    def _checked_ident_ids(self) -> list[str]:
        ids: list[str] = []
        for row in range(self.ident_table.rowCount()):
            box = self.ident_table.cellWidget(row, 0)
            if box is not None and box.isChecked():
                item = self.ident_table.item(row, 1)
                if item is not None:
                    ids.append(str(item.data(Qt.UserRole)))
        return ids

    def _on_read_ident(self) -> None:
        if self._svc is None:
            self._set_results([], "识别服务未装配。")
            return
        scope = self.scope_combo.currentData()
        book_ids: list[str] | None = None
        package_path: str | None = None
        try:
            if scope == "selected":
                book_ids = self._checked_ident_ids()
                if not book_ids:
                    self._set_results([], "当前勾选资料为空，请先勾选，或选择全部 / 单包作用域。")
                    return
            elif scope == "package":
                package_path = self.package_edit.text().strip() or None
                if package_path is None:
                    self._set_results([], "单包作用域需要填写资料包根目录路径。")
                    return
            suggestions = self._svc.suggest(book_ids, package_path)
        except Exception as exc:  # noqa: BLE001 - 界面兜底
            self._set_results([], f"读取识别建议失败：{self._mask(exc)}")
            return
        self._ident = {s.book_id: s for s in suggestions}
        self._invalidate_ident_preview()
        self._render_ident()
        self._set_results([], f"读取 {len(self._ident)} 本资料的识别建议（只读）。")

    def _render_ident(self) -> None:
        self.ident_table.blockSignals(True)
        self.ident_table.setRowCount(0)
        for s in self._ident.values():
            row = self.ident_table.rowCount()
            self.ident_table.insertRow(row)
            box = QCheckBox()
            self.ident_table.setCellWidget(row, 0, box)
            title_item = QTableWidgetItem(self._mask_title(s.old_title))
            title_item.setData(Qt.UserRole, s.book_id)
            title_item.setFlags(title_item.flags() & ~Qt.ItemIsEditable)
            self.ident_table.setItem(row, 1, title_item)

            privacy = self._privacy()
            title_edit = QLineEdit(self._mask_title(s.proposed_title))
            author_edit = QLineEdit(self._mask_author(s.proposed_author))
            # 隐私模式下候选文本已脱敏，不允许人工改写脱敏占位后回填。
            title_edit.setEnabled(not privacy)
            author_edit.setEnabled(not privacy)
            self.ident_table.setCellWidget(row, 2, title_edit)
            self.ident_table.setItem(row, 3, self._cell(self._mask_author(s.old_author)))
            self.ident_table.setCellWidget(row, 4, author_edit)
            self.ident_table.setItem(row, 5, self._cell(f"{s.title_source}/{s.author_source}"))
            self.ident_table.setItem(row, 6, self._cell(f"{s.confidence:.2f}"))
            self.ident_table.setItem(row, 7, self._cell(self._mask(s.risk)))
            self.ident_table.setItem(row, 8, self._cell(self._mask("、".join(s.reasons))))
        self.ident_table.blockSignals(False)

    @staticmethod
    def _cell(text: str) -> QTableWidgetItem:
        item = QTableWidgetItem(str(text or ""))
        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
        return item

    def _ident_drafts(self) -> dict[str, dict[str, str]]:
        """从当前勾选行收集人工编辑后的建议草稿（与原值不同且非空才纳入）。"""
        drafts: dict[str, dict[str, str]] = {}
        for row in range(self.ident_table.rowCount()):
            box = self.ident_table.cellWidget(row, 0)
            if box is None or not box.isChecked():
                continue
            book_id = str(self.ident_table.item(row, 1).data(Qt.UserRole))
            s = self._ident.get(book_id)
            if s is None:
                continue
            title_edit = self.ident_table.cellWidget(row, 2)
            author_edit = self.ident_table.cellWidget(row, 4)
            title = title_edit.text().strip() if title_edit is not None else ""
            author = author_edit.text().strip() if author_edit is not None else ""
            draft: dict[str, str] = {}
            if title and title != s.old_title:
                draft["title"] = title
            if author and author != s.old_author:
                draft["author"] = author
            if draft:
                drafts[book_id] = draft
        return drafts

    def _invalidate_ident_preview(self) -> None:
        self._ident_preview = None
        self._ident_preview_draft = None

    def _on_ident_preview(self) -> None:
        if self._svc is None:
            return
        drafts = self._ident_drafts()
        if not drafts:
            self._set_results([], "勾选行没有可变更的书名 / 作者建议。")
            return
        try:
            result = self._svc.preview(drafts)
        except Exception as exc:  # noqa: BLE001
            self._set_results([], f"预览异常：{self._mask(exc)}")
            return
        scope: dict[str, str] = {}
        for entry in result.entries:
            if entry.status == models.CHANGE_OK:
                scope[entry.book_id] = entry.expected_updated_at or ""
        if not scope:
            self._invalidate_ident_preview()
            self._set_results([], "预览无可变更条目（不存在 / 无效 / 与当前一致）。")
            return
        self._ident_preview = scope
        self._ident_preview_draft = dict(drafts)
        self._render_preview_entries(result.entries)
        self.notice.setText(f"预览完成：{len(scope)} 本可变更，确认后受控写回。")

    def _on_ident_apply(self) -> None:
        if self._svc is None:
            return
        drafts = self._ident_drafts()
        # 闸门：必须先预览，且当前取值 / 勾选集合与预览一致。
        if self._ident_preview is None or self._ident_preview_draft is None:
            self._set_results([], "请先点击「预览所选」，确认变更后再应用。")
            return
        if drafts != self._ident_preview_draft:
            self._invalidate_ident_preview()
            self._set_results([], "建议值已与上次预览不一致，请重新预览。")
            return
        choices = {bid: drafts[bid] for bid in self._ident_preview if bid in drafts}
        try:
            results = self._svc.apply(choices, scope=self._ident_preview)
        except Exception as exc:  # noqa: BLE001
            self._set_results([], f"应用异常：{self._mask(exc)}")
            return
        self._finish_apply(results)

    # ------------------------------------------------------------------ 简介重提取

    def _on_read_summaries(self) -> None:
        if self._svc is None:
            self._set_results([], "识别服务未装配。")
            return
        try:
            suggestions = self._svc.suggest_summaries(None)
        except Exception as exc:  # noqa: BLE001
            self._set_results([], f"提取简介候选失败：{self._mask(exc)}")
            return
        self._summaries = {s.book_id: s for s in suggestions}
        self._invalidate_summary_preview()
        self._render_summaries()
        self._set_results([], f"提取 {len(self._summaries)} 本资料的简介候选（只读）。")

    def _render_summaries(self) -> None:
        self.summary_table.blockSignals(True)
        self.summary_table.setRowCount(0)
        for s in self._summaries.values():
            row = self.summary_table.rowCount()
            self.summary_table.insertRow(row)
            box = QCheckBox()
            eligible = s.status == intro_clean.JUDGE_CHANGED
            box.setEnabled(eligible)
            self.summary_table.setCellWidget(row, 0, box)
            old_item = self._cell(self._mask_summary(s.old_summary))
            old_item.setData(Qt.UserRole, s.book_id)
            self.summary_table.setItem(row, 1, old_item)
            new_edit = QLineEdit(self._mask_summary(s.new_summary))
            new_edit.setEnabled(eligible and not self._privacy())
            self.summary_table.setCellWidget(row, 2, new_edit)
            self.summary_table.setItem(row, 3, self._cell(_STATUS_LABELS.get(s.status, s.status)))
            self.summary_table.setItem(row, 4, self._cell(self._mask("、".join(s.reasons))))
            self.summary_table.setItem(row, 5, self._cell(self._mask(s.source_sha256[:12])))
        self.summary_table.blockSignals(False)

    def _summary_choices(self) -> tuple[dict[str, str], list[Any]]:
        choices: dict[str, str] = {}
        picked: list[Any] = []
        for row in range(self.summary_table.rowCount()):
            box = self.summary_table.cellWidget(row, 0)
            if box is None or not box.isChecked():
                continue
            book_id = str(self.summary_table.item(row, 1).data(Qt.UserRole))
            s = self._summaries.get(book_id)
            if s is None or s.status != intro_clean.JUDGE_CHANGED:
                continue
            edit = self.summary_table.cellWidget(row, 2)
            new_text = edit.text().strip() if edit is not None else ""
            choices[book_id] = new_text
            picked.append(s)
        return choices, picked

    def _invalidate_summary_preview(self) -> None:
        self._summary_preview = None
        self._summary_preview_draft = None

    def _on_summary_preview(self) -> None:
        if self._svc is None:
            return
        choices, picked = self._summary_choices()
        if not choices:
            self._set_results([], "勾选行没有可回填的 changed 简介候选。")
            return
        draft = {bid: {"summary": text} for bid, text in choices.items()}
        try:
            self._svc.preview_summaries(draft)
        except Exception as exc:  # noqa: BLE001
            self._set_results([], f"预览异常：{self._mask(exc)}")
            return
        # 回填白名单快照：只收 changed 候选，绑定旧简介快照与来源身份。
        scope = self._svc.summary_scope(picked)
        if not scope:
            self._invalidate_summary_preview()
            self._set_results([], "无可预览的简介候选。")
            return
        self._summary_preview = scope
        self._summary_preview_draft = dict(choices)
        self._set_results([], f"预览完成：{len(scope)} 本简介候选可回填。")

    def _on_summary_apply(self) -> None:
        if self._svc is None:
            return
        choices, _picked = self._summary_choices()
        if self._summary_preview is None or self._summary_preview_draft is None:
            self._set_results([], "请先点击「预览所选」，确认候选后再回填。")
            return
        if choices != self._summary_preview_draft:
            self._invalidate_summary_preview()
            self._set_results([], "候选简介已与上次预览不一致，请重新预览。")
            return
        draft = {bid: {"summary": text} for bid, text in choices.items()}
        try:
            results = self._svc.apply_summaries(draft, scope=self._summary_preview)
        except Exception as exc:  # noqa: BLE001
            self._set_results([], f"回填异常：{self._mask(exc)}")
            return
        self._finish_apply(results)

    # ------------------------------------------------------------------ 完结扫描

    def _checked_completion_ids(self) -> list[str]:
        ids: list[str] = []
        for row in range(self.compl_table.rowCount()):
            box = self.compl_table.cellWidget(row, 0)
            if box is not None and box.isChecked():
                item = self.compl_table.item(row, 1)
                if item is not None:
                    ids.append(str(item.data(Qt.UserRole)))
        return ids

    def _on_read_completions(self) -> None:
        if self._batch is None:
            self._set_results([], "完结扫描服务未装配。")
            return
        book_ids: list[str] | None = None
        if self.compl_scope_combo.currentData() == "selected":
            book_ids = self._checked_completion_ids()
            if not book_ids:
                self._completions = {}
                self._compl_state = {}
                self._compl_selected = set()
                self._render_completions()
                self._set_results([], "当前勾选资料为空，请先勾选，或选择全部符合条件资料。")
                return
        try:
            results = self._batch.scan(book_ids)
        except Exception as exc:  # noqa: BLE001
            self._set_results([], f"完结扫描失败：{self._mask(exc)}")
            return
        self._completions = {r.book_id: r for r in results}
        self._compl_state = {r.book_id: r.current_completion for r in results}
        self._compl_selected = {
            bid for bid in self._compl_selected if bid in self._completions
        }
        self._render_completions()
        self._set_results([], f"扫描 {len(self._completions)} 本资料（只读，未改写状态）。")

    def _render_completions(self) -> None:
        self.compl_table.blockSignals(True)
        self.compl_table.setRowCount(0)
        for r in self._completions.values():
            row = self.compl_table.rowCount()
            self.compl_table.insertRow(row)
            box = QCheckBox()
            box.setChecked(r.book_id in self._compl_selected)
            self.compl_table.setCellWidget(row, 0, box)
            name_item = self._cell(self._mask(r.title or r.book_id))
            name_item.setData(Qt.UserRole, r.book_id)
            self.compl_table.setItem(row, 1, name_item)
            self.compl_table.setItem(row, 2, self._cell(self._mask(
                self._compl_state.get(r.book_id, r.current_completion))))
            self.compl_table.setItem(row, 3, self._cell(self._mask(r.suggestion)))
            self.compl_table.setItem(row, 4, self._cell(self._mask(r.reason)))
            combo = QComboBox()
            for value in models.COMPLETION_VALUES:
                combo.addItem(value, value)
            default = r.suggestion if r.suggestion in models.COMPLETION_VALUES else models.COMPLETION_UNKNOWN
            combo.setCurrentIndex(max(0, combo.findData(default)))
            self.compl_table.setCellWidget(row, 5, combo)
        self.compl_table.blockSignals(False)

    def _checked_completion_choices(self) -> dict[str, str]:
        choices: dict[str, str] = {}
        for row in range(self.compl_table.rowCount()):
            box = self.compl_table.cellWidget(row, 0)
            if box is None or not box.isChecked():
                continue
            book_id = str(self.compl_table.item(row, 1).data(Qt.UserRole))
            combo = self.compl_table.cellWidget(row, 5)
            if combo is not None:
                choices[book_id] = str(combo.currentData())
        self._compl_selected = set(choices.keys())
        return choices

    def _on_compl_apply(self) -> None:
        if self._batch is None:
            return
        choices = self._checked_completion_choices()
        if not choices:
            self._set_results([], "请先勾选要回写完结状态的资料。")
            return
        try:
            results = self._batch.apply(choices, actor=_ACTOR)
        except Exception as exc:  # noqa: BLE001
            self._set_results([], f"完结状态回写异常：{self._mask(exc)}")
            return
        for res in results:
            bid = res.get("book_id")
            if res.get("ok") and bid in choices:
                self._compl_state[bid] = choices[bid]
        self._finish_apply(results)
        # 回写后只按缓存建议重渲染，不重扫（已确认条目会被候选过滤滤掉）。
        self._render_completions()

    def _on_compl_pending(self) -> None:
        if self._batch is None:
            return
        book_ids = list(self._checked_completion_choices().keys())
        if not book_ids:
            self._set_results([], "请先勾选要送入待整理的资料。")
            return
        try:
            results = self._batch.send_to_pending(book_ids, actor=_ACTOR, note="完结扫描后需进一步处理")
        except Exception as exc:  # noqa: BLE001
            self._set_results([], f"送入待整理失败：{self._mask(exc)}")
            return
        self._finish_apply(results)

    # ------------------------------------------------------------------ 标签 / 平台

    @staticmethod
    def _tag_text(serialized: str) -> str:
        return tags_mod.tags_to_text(tags_mod.parse_tags(serialized))

    def _on_read_meta(self) -> None:
        if self._svc is None:
            self._set_results([], "识别服务未装配。")
            return
        try:
            tag_suggestions = self._svc.suggest_tags(None)
            platform_suggestions = self._svc.suggest_platforms(None)
        except Exception as exc:  # noqa: BLE001
            self._set_results([], f"读取标签 / 平台候选失败：{self._mask(exc)}")
            return
        self._tags = {s.book_id: s for s in tag_suggestions}
        self._platforms = {s.book_id: s for s in platform_suggestions}
        self._meta_tag_scope = None
        self._meta_plat_scope = None
        self._meta_selected = None
        self._render_meta()
        self._set_results(
            [], f"读取 {len(self._tags)} 条标签、{len(self._platforms)} 条平台候选（只读）。"
        )

    def _render_meta(self) -> None:
        self.meta_table.blockSignals(True)
        self.meta_table.setRowCount(0)
        book_ids = sorted(set(self._tags) | set(self._platforms))
        for book_id in book_ids:
            t = self._tags.get(book_id)
            p = self._platforms.get(book_id)
            row = self.meta_table.rowCount()
            self.meta_table.insertRow(row)
            tag_eligible = bool(t and t.status in _META_ELIGIBLE)
            plat_eligible = bool(p and p.status in _META_ELIGIBLE)
            box = QCheckBox()
            box.setEnabled(tag_eligible or plat_eligible)
            self.meta_table.setCellWidget(row, 0, box)

            name_item = self._cell(self._mask(book_id))
            name_item.setData(Qt.UserRole, book_id)
            self.meta_table.setItem(row, 1, name_item)

            old_tags = self._tag_text(t.old_tags) if t else ""
            new_tags = self._tag_text(t.new_tags) if t else ""
            old_plat = p.old_platform if p else ""
            new_plat = p.new_platform if p else ""
            status = t.status if t else (p.status if p else "empty")
            reasons = tuple((t.reasons if t else ())) + tuple((p.reasons if p else ()))
            fingerprint = (t.source_sha256 if t else (p.source_sha256 if p else ""))

            self.meta_table.setItem(row, 2, self._cell(self._mask(old_tags)))
            self.meta_table.setItem(row, 3, self._cell(self._mask(new_tags)))
            self.meta_table.setItem(row, 4, self._cell(self._mask(old_plat)))
            self.meta_table.setItem(row, 5, self._cell(self._mask(new_plat)))
            self.meta_table.setItem(row, 6, self._cell(_META_STATUS_LABELS.get(status, status)))
            self.meta_table.setItem(row, 7, self._cell(self._mask("、".join(reasons))))
            self.meta_table.setItem(row, 8, self._cell(self._mask(fingerprint[:12])))
        self.meta_table.blockSignals(False)

    def _meta_checked_ids(self) -> list[str]:
        ids: list[str] = []
        for row in range(self.meta_table.rowCount()):
            box = self.meta_table.cellWidget(row, 0)
            if box is not None and box.isChecked():
                item = self.meta_table.item(row, 1)
                if item is not None:
                    ids.append(str(item.data(Qt.UserRole)))
        return ids

    def _meta_choices(self) -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]]:
        tag_choices: dict[str, dict[str, str]] = {}
        plat_choices: dict[str, dict[str, str]] = {}
        for book_id in self._meta_checked_ids():
            t = self._tags.get(book_id)
            p = self._platforms.get(book_id)
            if t and t.status in _META_ELIGIBLE and t.new_tags.strip():
                tag_choices[book_id] = {"tags": t.new_tags}
            if p and p.status in _META_ELIGIBLE and p.new_platform.strip():
                plat_choices[book_id] = {"source_platform": p.new_platform}
        return tag_choices, plat_choices

    def _on_meta_preview(self) -> None:
        if self._svc is None:
            return
        tag_choices, plat_choices = self._meta_choices()
        if not tag_choices and not plat_choices:
            self._set_results([], "勾选行没有可回填的标签 / 平台候选。")
            return
        try:
            tag_scope = self._svc.tag_scope(list(self._tags.values()))
            plat_scope = self._svc.platform_scope(list(self._platforms.values()))
        except Exception as exc:  # noqa: BLE001
            self._set_results([], f"预览异常：{self._mask(exc)}")
            return
        selected = set(self._meta_checked_ids())
        self._meta_tag_scope = {k: v for k, v in tag_scope.items() if k in selected}
        self._meta_plat_scope = {k: v for k, v in plat_scope.items() if k in selected}
        self._meta_selected = selected
        if not self._meta_tag_scope and not self._meta_plat_scope:
            self._set_results([], "无可预览的标签 / 平台候选。")
            return
        self._set_results([], f"预览完成：{len(self._meta_tag_scope)} 条标签、"
                              f"{len(self._meta_plat_scope)} 条平台候选可回填。")

    def _on_meta_apply(self) -> None:
        if self._svc is None:
            return
        if self._meta_tag_scope is None or self._meta_plat_scope is None or self._meta_selected is None:
            self._set_results([], "请先点击「预览所选」，确认候选后再回填。")
            return
        tag_choices, plat_choices = self._meta_choices()
        selected = set(self._meta_checked_ids())
        if selected != self._meta_selected:
            self._meta_tag_scope = None
            self._meta_plat_scope = None
            self._meta_selected = None
            self._set_results([], "勾选集合已与上次预览不一致，请重新预览。")
            return
        override = self.meta_override_check.isChecked()
        results: list[dict[str, Any]] = []
        try:
            tag_choices = {k: v for k, v in tag_choices.items() if k in self._meta_tag_scope}
            plat_choices = {k: v for k, v in plat_choices.items() if k in self._meta_plat_scope}
            # 同书标签 + 平台合并为单次受控写回，避免先后两次写回推后 updated_at、
            # 使第二次乐观并发快照误判过期；门禁 / 候选双绑定口径不变。
            results = self._svc.apply_meta(
                tag_choices, plat_choices,
                tag_scope=self._meta_tag_scope, plat_scope=self._meta_plat_scope,
                override_tags=override, override_platform=override,
            )
        except Exception as exc:  # noqa: BLE001
            self._set_results([], f"回填异常：{self._mask(exc)}")
            return
        self._finish_apply(results)

    # ------------------------------------------------------------------ 结果渲染

    def _render_preview_entries(self, entries: Any) -> None:
        self._render_results([
            {
                "book_id": e.book_id,
                "ok": e.status == models.CHANGE_OK,
                "outcome": e.status,
                "changed": e.status == models.CHANGE_OK,
                "reason": e.reason,
            }
            for e in entries
        ])

    def _finish_apply(self, results: list[dict[str, Any]]) -> None:
        self._render_results(results)
        ok = sum(1 for r in results if r.get("ok"))
        changed = sum(1 for r in results if r.get("changed", bool(r.get("ok"))))
        self.notice.setText(f"应用完成：成功 {ok}/{len(results)}，实际变更 {changed}。")

    def _set_results(self, results: list[dict[str, Any]], note: str) -> None:
        self._render_results(results)
        self.notice.setText(note)

    def _render_results(self, results: list[dict[str, Any]]) -> None:
        self._results = list(results)
        self.result_table.setRowCount(0)
        for item in results:
            row = self.result_table.rowCount()
            self.result_table.insertRow(row)
            ok = bool(item.get("ok"))
            outcome = item.get("outcome") or ("success" if ok else "failed")
            changed = bool(item["changed"]) if "changed" in item else ok
            reason = self._mask(item.get("reason", ""))
            if item.get("override"):
                reason = f"{reason}（人工覆盖扫描建议）" if reason else "人工覆盖扫描建议"
            values = (
                self._mask(item.get("book_id", "")),
                _outcome_label(outcome),
                "是" if changed else "否",
                reason,
            )
            for col, value in enumerate(values):
                self.result_table.setItem(row, col, self._cell(value))

    # ------------------------------------------------------------------ 刷新约定

    def refresh(self) -> None:
        """主窗口切到本页时重读建议缓存对应的只读列表（不触发写回）。"""
        if self._ident:
            self._render_ident()
        if self._summaries:
            self._render_summaries()
        if self._completions:
            self._render_completions()
        if self._tags or self._platforms:
            self._render_meta()

    def refresh_presentation(self) -> None:
        """隐私 / 准入结论变化后由主窗口触发刷新。"""
        self.refresh()

    # ---- 对外只读测试钩子（不触发任何写库）----

    def identify_count(self) -> int:
        return len(self._ident)

    def summary_count(self) -> int:
        return len(self._summaries)

    def completion_count(self) -> int:
        return len(self._completions)

    def tag_count(self) -> int:
        return len(self._tags)

    def platform_count(self) -> int:
        return len(self._platforms)

    def batch_results(self) -> list[dict[str, Any]]:
        return list(self._results)

    def has_services(self) -> bool:
        return self._svc is not None or self._batch is not None
