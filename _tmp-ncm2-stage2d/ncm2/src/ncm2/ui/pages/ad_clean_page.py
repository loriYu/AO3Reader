"""广告诊断 / 受控清洗闭环页（C2-C5-R3）。

真实服务接线：本页只调用 :class:`AdCleanService` 的真实方法，不使用 mock 服务、
假数据或静态结果。扫描 / 预览 / 列表重读均为只读；确认写回、取消、恢复均经服务层
既有 ProtectedOperationEntry / PathGuard / 许可消费 / 审计 / 元数据网关链路，页面
不另造平行写入体系。

边界（与服务层 R1/R2 口径一致）：
- 扫描只读：单本 / 批量扫描只落诊断留痕，不修改正文、简介、文件；
- 预览只读：差异对照在内存中形成，未经用户明确确认不写回；
- 写回逐本独立结果：成功 / 拒绝 / 失败 / 存疑（uncertain）分档展示，部分失败不
  伪装整批成功；uncertain 不得显示为成功；
- 批量确认的 ``scope`` 严格对应当前列表中已预览的 scan_id 集合；未经预览的记录
  不进入白名单；scope 为空 / 缺失由服务层拒绝整批；
- 隐私模式：正文、广告原文、本地路径、备份路径、指纹与敏感诊断一律脱敏，
  异常提示 / 状态栏 / tooltip 不同旁路泄露原文；
- 服务未注入时页面保持只读空态，不挂载可执行写入口。
"""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...security import Action, Category, Scope
from ...security.redact_ext import redact_extended
from ..presentation import (
    ENTRY_DISABLED,
    ENTRY_HIDDEN,
    ENTRY_UNAVAILABLE,
    ENTRY_ENABLED,
    is_entry_enabled,
    is_entry_visible,
)

#: 扫描记录状态 -> 展示文案。
_STATUS_LABELS: dict[str, str] = {
    "previewed": "待确认",
    "rejected": "已拒绝",
    "written": "已清洗",
    "failed": "失败 / 已还原",
    "restored": "已还原",
}

#: 裁决动作选项（空串表示沿用服务默认规则，不逐行覆盖）。
_DECISION_OPTIONS = ("默认", "drop", "keep", "edit")

#: 结果表表头。
_RESULT_COLUMNS = ("资料", "结果", "变更", "原因 / 说明")

#: 命中明细表头（首列为批量勾选，其后为诊断与裁决）。
_ISSUE_COLUMNS = ("勾选", "行号", "规则", "置信度", "命中片段", "上下文", "裁决", "裁决文本")


def _outcome_label(outcome: str) -> str:
    return {
        "success": "成功",
        "denied": "拒绝",
        "failed": "失败",
        "uncertain": "存疑",
    }.get(outcome, outcome)


class AdCleanPage(QWidget):
    """广告诊断预览 + 人工裁决 + 受控清洗 / 恢复页。"""

    def __init__(
        self,
        service: Any = None,
        presentation: object | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._svc = service
        self._pres = presentation
        # scan_id -> 视图；只收录本页从真实服务重读的记录。
        self._scans: dict[str, dict[str, Any]] = {}
        self._current_id: Optional[str] = None
        self._preview: Optional[dict[str, Any]] = None
        self._batch_results: list[dict[str, Any]] = []
        # 已成功加载预览的 scan_id 白名单：仅真实打开记录并成功取得 preview 后才入列；
        # 仅出现在列表、仅被勾选、刷新重读、预览失败都不取得资格。新扫描产生新 scan_id，
        # 不继承旧记录的预览资格。
        self._previewed: set[str] = set()
        # 命中明细行辅助映射：行号 -> {scan_id, line_no}
        self._issue_rows: list[dict[str, Any]] = []

        self._build_ui()
        self.refresh_presentation()

    # ------------------------------------------------------------------ 界面

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        self.notice = QLabel("只读诊断：扫描与预览不会修改原始资料；确认后才受控写回。")
        self.notice.setObjectName("Stat")
        root.addWidget(self.notice)

        # 扫描控制行。
        controls = QHBoxLayout()
        self.scan_all_btn = QPushButton("扫描全部资料")
        self.scan_all_btn.clicked.connect(self._on_scan_all)
        self.book_id_edit = QLineEdit()
        self.book_id_edit.setPlaceholderText("单本 book_id（可选）")
        self.scan_single_btn = QPushButton("扫描单本")
        self.scan_single_btn.clicked.connect(self._on_scan_single)
        self.scan_checked_btn = QPushButton("扫描所选")
        self.scan_checked_btn.clicked.connect(self._on_scan_checked)
        self.refresh_btn = QPushButton("刷新记录")
        self.refresh_btn.clicked.connect(self.refresh)
        controls.addWidget(self.scan_all_btn)
        controls.addWidget(self.book_id_edit, 1)
        controls.addWidget(self.scan_single_btn)
        controls.addWidget(self.scan_checked_btn)
        controls.addWidget(self.refresh_btn)
        root.addLayout(controls)

        self.summary_label = QLabel("")
        self.summary_label.setObjectName("Stat")
        root.addWidget(self.summary_label)

        splitter = QSplitter(Qt.Horizontal)
        root.addWidget(splitter, stretch=1)

        # 左侧：扫描记录列表。
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.scan_list = QTableWidget(0, 2)
        self.scan_list.setHorizontalHeaderLabels(("纳入批量", "资料 / 状态"))
        self.scan_list.verticalHeader().setVisible(False)
        self.scan_list.setEditTriggers(QTableWidget.NoEditTriggers)
        self.scan_list.setSelectionBehavior(QTableWidget.SelectRows)
        self.scan_list.setAlternatingRowColors(True)
        self.scan_list.itemClicked.connect(self._on_item_clicked)
        left_layout.addWidget(self.scan_list)
        splitter.addWidget(left)

        # 右侧：诊断明细 + 差异对照。
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)

        self.book_label = QLabel("")
        self.book_label.setWordWrap(True)
        self.status_label = QLabel("")
        self.status_label.setObjectName("Stat")
        right_layout.addWidget(self.book_label)
        right_layout.addWidget(self.status_label)

        self.issues_table = QTableWidget(0, len(_ISSUE_COLUMNS))
        self.issues_table.setHorizontalHeaderLabels(_ISSUE_COLUMNS)
        self.issues_table.verticalHeader().setVisible(False)
        self.issues_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.issues_table.setAlternatingRowColors(True)
        right_layout.addWidget(self.issues_table, stretch=1)

        diff = QHBoxLayout()
        diff.addWidget(QLabel("原简介："))
        self.original_summary_view = QPlainTextEdit()
        self.original_summary_view.setReadOnly(True)
        diff.addWidget(self.original_summary_view)
        diff.addWidget(QLabel("拟清洗简介："))
        self.cleaned_summary_view = QPlainTextEdit()
        self.cleaned_summary_view.setReadOnly(True)
        diff.addWidget(self.cleaned_summary_view)
        right_layout.addLayout(diff)

        body_diff = QHBoxLayout()
        body_diff.addWidget(QLabel("原正文："))
        self.original_body_view = QPlainTextEdit()
        self.original_body_view.setReadOnly(True)
        body_diff.addWidget(self.original_body_view)
        body_diff.addWidget(QLabel("清洗预览："))
        self.cleaned_body_view = QPlainTextEdit()
        self.cleaned_body_view.setReadOnly(True)
        body_diff.addWidget(self.cleaned_body_view)
        right_layout.addLayout(body_diff)

        self.backup_label = QLabel("")
        self.backup_label.setWordWrap(True)
        right_layout.addWidget(self.backup_label)

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)

        # 受控动作行。
        action_row = QHBoxLayout()
        self.confirm_single_btn = QPushButton("确认清洗本")
        self.confirm_single_btn.clicked.connect(self._on_confirm_single)
        self.confirm_batch_btn = QPushButton("批量确认所选")
        self.confirm_batch_btn.clicked.connect(self._on_confirm_batch)
        self.cancel_btn = QPushButton("取消本记录")
        self.cancel_btn.clicked.connect(self._on_cancel)
        self.restore_btn = QPushButton("按备份恢复本")
        self.restore_btn.clicked.connect(self._on_restore)
        action_row.addWidget(self.confirm_single_btn)
        action_row.addWidget(self.confirm_batch_btn)
        action_row.addWidget(self.cancel_btn)
        action_row.addWidget(self.restore_btn)
        action_row.addStretch(1)
        root.addLayout(action_row)

        # 逐本结果表。
        root.addWidget(QLabel("执行结果（逐本独立，部分失败不代表整批成功）："))
        self.result_table = QTableWidget(0, len(_RESULT_COLUMNS))
        self.result_table.setHorizontalHeaderLabels(_RESULT_COLUMNS)
        self.result_table.verticalHeader().setVisible(False)
        self.result_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.result_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.result_table.setAlternatingRowColors(True)
        root.addWidget(self.result_table, stretch=1)

        self._apply_action_states()

    # ------------------------------------------------------------------ 脱敏

    def _mask(self, value: object) -> str:
        """展示前经扩展脱敏；隐私模式下经 presentation 占位，不旁路原文 / 路径。"""
        text = redact_extended(value)
        if self._pres is not None and self._pres.privacy_enabled:
            return self._pres.error_text(text) or "—"
        return text

    def _mask_path(self, value: object) -> str:
        if self._pres is not None:
            return self._pres.path(value)
        return redact_extended(value)

    def _mask_fingerprint(self, value: object) -> str:
        if self._pres is not None:
            return self._pres.fingerprint(value)
        return redact_extended(value)

    # ------------------------------------------------------------------ 准入

    def _entry_writable(self) -> bool:
        return self._svc is not None

    def _action_state(self, scope: Scope = Scope.SINGLE) -> str:
        if self._pres is None:
            return ENTRY_DISABLED
        try:
            return self._pres.entry_state(
                action=Action.LOCAL_WRITE, category=Category.LOCAL, scope=scope,
            )
        except Exception:  # noqa: BLE001 - 上下文异常 fail-closed，不按允许处理
            return ENTRY_DISABLED

    def _action_allowed(self, scope: Scope = Scope.SINGLE) -> bool:
        """仅服务已装配且准入明确允许（enabled）才放行；其余一律不可操作。"""
        return self._entry_writable() and self._action_state(scope) == ENTRY_ENABLED

    def _apply_action_states(self) -> None:
        writable = self._entry_writable()
        state = self._action_state(Scope.SELECTED)
        enabled = writable and state == ENTRY_ENABLED
        visible = is_entry_visible(state)
        for btn in (self.confirm_single_btn, self.confirm_batch_btn,
                    self.cancel_btn, self.restore_btn):
            btn.setEnabled(enabled)
            btn.setVisible(visible)
        if not writable:
            self.notice.setText("广告清洗服务未装配：仅提供只读空态，写回 / 恢复不可用。")
        elif state == ENTRY_HIDDEN:
            self.notice.setText("受控写回被准入策略拒绝，清洗 / 恢复不可用。")
        elif state == ENTRY_ENABLED:
            self.notice.setText("受控写回已装配：确认后正文 / 简介才会写回，可按备份恢复。")
        elif state == ENTRY_UNAVAILABLE:
            self.notice.setText("准入闸门未装配（挂账①）：服务层兜底校验，写回不可在本层放行。")
        else:
            self.notice.setText("受控写回当前不可用（准入未通过或闸门未装配）；仅提供只读预览。")

    # ------------------------------------------------------------------ 扫描

    def _require_service(self) -> bool:
        if self._svc is None:
            self.status_label.setText("广告清洗服务未装配。")
            return False
        return True

    def _run_scan(self, book_ids: Optional[list[str]]) -> None:
        if not self._require_service():
            return
        try:
            results = self._svc.scan_books(book_ids)
        except Exception as exc:  # noqa: BLE001 - 界面兜底，不崩溃
            self._batch_results = []
            self.status_label.setText(self._mask(f"扫描异常：{exc}"))
            return
        # 扫描后重读列表真实状态，不依赖内存旧值。
        self.refresh()
        ok = sum(1 for r in results if r.get("status") == "previewed")
        self.summary_label.setText(
            f"本次扫描 {len(results)} 本；待确认 {ok} 本。"
            if self._pres is None or not self._pres.privacy_enabled
            else f"本次扫描 {len(results)} 本。"
        )

    def _on_scan_all(self) -> None:
        self._run_scan(None)

    def _on_scan_single(self) -> None:
        book_id = self.book_id_edit.text().strip()
        if not book_id:
            return
        self._run_scan([book_id])

    def _checked_scan_ids(self) -> list[str]:
        ids: list[str] = []
        for row in range(self.scan_list.rowCount()):
            box = self.scan_list.cellWidget(row, 0)
            if box is not None and box.isChecked():
                item = self.scan_list.item(row, 1)
                scan_id = item.data(Qt.UserRole) if item is not None else None
                if scan_id:
                    ids.append(scan_id)
        return ids

    def _on_scan_checked(self) -> None:
        # 勾选记录对应的是 book_id；重新扫描这些书。未勾选时不动作，
        # 不得退化为全库扫描（None=全库仅由“扫描全部资料”显式入口触发）。
        book_ids = []
        for scan_id in self._checked_scan_ids():
            view = self._scans.get(scan_id)
            if view and view.get("book_id"):
                book_ids.append(view["book_id"])
        if not book_ids:
            return
        self._run_scan(book_ids)

    # ------------------------------------------------------------------ 列表 / 选择

    def refresh(self) -> None:
        """从真实服务重读扫描记录；读取失败留空态，不抛到界面外。"""
        self._scans = {}
        if self._svc is None:
            self._render_list()
            return
        try:
            rows = self._svc.list_scans()
        except Exception as exc:  # noqa: BLE001
            rows = []
            self.status_label.setText(self._mask(f"读取扫描记录失败：{exc}"))
        for view in rows:
            self._scans[view["scan_id"]] = view
        self._render_list()
        # 刷新后若当前记录仍在，重新拉取其真实预览状态。
        if self._current_id and self._current_id in self._scans:
            self._load_preview(self._current_id)
        elif self.scan_list.rowCount():
            self.scan_list.setCurrentCell(0, 1)

    def _render_list(self) -> None:
        self.scan_list.blockSignals(True)
        self.scan_list.setRowCount(0)
        for scan_id, view in self._scans.items():
            row = self.scan_list.rowCount()
            self.scan_list.insertRow(row)
            checkbox = QCheckBox()
            self.scan_list.setCellWidget(row, 0, checkbox)
            status = _STATUS_LABELS.get(view.get("status", ""), view.get("status", ""))
            label = f"{self._mask(view.get('book_id', ''))} · {status}"
            item = QTableWidgetItem(label)
            item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            item.setData(Qt.UserRole, scan_id)
            self.scan_list.setItem(row, 1, item)
        self.scan_list.blockSignals(False)

    def _on_item_clicked(self, item: QTableWidgetItem) -> None:
        if item is None:
            return
        row = item.row()
        item = self.scan_list.item(row, 1)
        if item is None:
            return
        scan_id = item.data(Qt.UserRole)
        if scan_id:
            self._load_preview(scan_id)

    def open_book(self, book_id: str) -> None:
        """从资料页 / 详情页进入：定位该书已有最新扫描记录并预览。"""
        if not self._require_service():
            return
        latest = self._svc.latest_scan_for_book(book_id)
        if latest is None:
            # 无既有记录：不自动扫描写留痕，提示由用户主动触发单本扫描。
            self.book_id_edit.setText(book_id)
            self.status_label.setText("该书暂无诊断记录，可在上方按 book_id 扫描。")
            return
        self.refresh()
        self._load_preview(latest["scan_id"])

    # ------------------------------------------------------------------ 明细渲染

    def _load_preview(self, scan_id: str) -> None:
        if not self._require_service():
            return
        try:
            preview = self._svc.preview(scan_id)
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(self._mask(f"预览异常：{exc}"))
            return  # 预览异常：不得取得预览资格
        if preview is None:
            self.status_label.setText("扫描记录不存在。")
            return  # 记录不存在：不得取得预览资格
        self._previewed.add(scan_id)
        self._current_id = scan_id
        self._preview = preview
        self._render_detail(preview)

    def _render_detail(self, view: dict[str, Any]) -> None:
        status = _STATUS_LABELS.get(view.get("status", ""), view.get("status", ""))
        self.book_label.setText(
            f"资料：{self._mask(view.get('book_id', ''))}　记录：{self._mask(view.get('scan_id', ''))}"
        )
        self.status_label.setText(f"状态：{status}　{self._mask(view.get('note', ''))}")

        # 简介对照。
        self.original_summary_view.setPlainText(
            self._mask(view.get("original_summary", ""))
            if self._pres is not None and self._pres.privacy_enabled
            else view.get("original_summary", "") or ""
        )
        self.cleaned_summary_view.setPlainText(
            self._mask(view.get("cleaned_summary", ""))
            if self._pres is not None and self._pres.privacy_enabled
            else view.get("cleaned_summary", "") or ""
        )

        # 正文差异（预览接口计算；隐私模式不取回正文）。
        if self._pres is not None and self._pres.privacy_enabled:
            self.original_body_view.setPlainText(self._pres.preview_hidden())
            self.cleaned_body_view.setPlainText(self._pres.preview_hidden())
        else:
            self.original_body_view.setPlainText(view.get("preview_body_original", "") or "")
            self.cleaned_body_view.setPlainText(view.get("preview_body_cleaned", "") or "")

        # 命中明细。
        self.issues_table.blockSignals(True)
        self.issues_table.setRowCount(0)
        self._issue_rows = []
        issues = list(view.get("body_issues", []))
        for issue in issues:
            row = self.issues_table.rowCount()
            self.issues_table.insertRow(row)
            checkbox = QCheckBox()
            self.issues_table.setCellWidget(row, 0, checkbox)
            line_no = issue.get("line_no", "")
            values = (
                "",
                str(line_no),
                self._mask(issue.get("rule", "")),
                self._mask(issue.get("confidence", "")),
                self._mask(issue.get("line", "")),
                self._mask(issue.get("context", "")),
            )
            for col, value in enumerate(values, start=1):
                item = QTableWidgetItem(str(value))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.issues_table.setItem(row, col, item)
            combo = QComboBox()
            combo.addItems(_DECISION_OPTIONS)
            self.issues_table.setCellWidget(row, 6, combo)
            edit_edit = QLineEdit()
            edit_edit.setPlaceholderText("edit 替换文本")
            self.issues_table.setCellWidget(row, 7, edit_edit)
            self._issue_rows.append({"scan_id": view["scan_id"], "line_no": line_no})
        self.issues_table.blockSignals(False)

        # 备份 / 指纹信息。
        backup = view.get("backup_path") or ""
        orig_sha = self._mask_fingerprint(view.get("original_sha256", ""))
        clean_sha = self._mask_fingerprint(view.get("cleaned_sha256", ""))
        self.backup_label.setText(
            f"备份：{self._mask_path(backup) or '—'}　原始指纹 {orig_sha} / {view.get('original_size', 0)} B"
            f"　清洗指纹 {clean_sha} / {view.get('cleaned_size', 0)} B"
        )

        preview_error = view.get("preview_error")
        if preview_error:
            self.status_label.setText(self._mask(f"预览受限：{preview_error}"))

    # ------------------------------------------------------------------ 裁决收集

    def _collect_decisions(self, scan_id: str) -> dict[int, dict[str, str]]:
        decisions: dict[int, dict[str, str]] = {}
        for idx, row in enumerate(self._issue_rows):
            if row["scan_id"] != scan_id:
                continue
            combo = self.issues_table.cellWidget(idx, 6)
            edit_edit = self.issues_table.cellWidget(idx, 7)
            if combo is None:
                continue
            action = combo.currentText()
            if action == "默认":
                continue
            text = edit_edit.text().strip() if edit_edit is not None else ""
            try:
                line_no = int(row["line_no"])
            except (TypeError, ValueError):
                continue
            decisions[line_no] = {"action": action, "text": text}
        return decisions

    # ------------------------------------------------------------------ 受控动作

    def _current_view(self) -> Optional[dict[str, Any]]:
        if self._current_id is None:
            return None
        return self._scans.get(self._current_id) or self._preview

    def _render_single_result(self, view: dict[str, Any], res: Any) -> None:
        self._batch_results = [{
            "book_id": view.get("book_id", ""),
            "ok": res.ok,
            "outcome": res.outcome.value,
            "reason": res.reason,
            "changed": bool(res.payload and res.payload.get("changed")),
        }]
        self._render_results()

    def _render_results(self) -> None:
        self.result_table.setRowCount(0)
        for item in self._batch_results:
            row = self.result_table.rowCount()
            self.result_table.insertRow(row)
            values = (
                self._mask(item.get("book_id", "")),
                _outcome_label(item.get("outcome", "")),
                "是" if item.get("changed") else "否",
                self._mask(item.get("reason", "")),
            )
            for col, value in enumerate(values):
                cell = QTableWidgetItem(str(value))
                cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                self.result_table.setItem(row, col, cell)

    def _on_confirm_single(self) -> None:
        if not self._action_allowed(Scope.SINGLE):
            self.status_label.setText("受控写回当前不可用，已拒绝放行。")
            return
        view = self._current_view()
        if view is None:
            self.status_label.setText("当前没有可确认的诊断记录。")
            return
        decisions = self._collect_decisions(view["scan_id"])
        res = self._svc.confirm(view["scan_id"], decisions=decisions, actor="ui")
        self._render_single_result(view, res)
        self.refresh()

    def _on_confirm_batch(self) -> None:
        if not self._action_allowed(Scope.SELECTED):
            self.status_label.setText("受控写回当前不可用，已拒绝放行。")
            return
        checked = {sid for sid in self._checked_scan_ids()}
        if not checked:
            self.status_label.setText("批量确认缺少已勾选记录范围，整批拒绝。")
            self._batch_results = []
            self._render_results()
            return
        # 白名单：只有已成功打开预览的记录方可纳入批量确认；只要有一条尚未预览，
        # 整批拒绝，不静默剔除后继续写回。
        not_previewed = checked - self._previewed
        if not_previewed:
            self.status_label.setText(
                f"批量确认被拒绝：{len(not_previewed)} 条记录尚未打开预览，整批不予写回。"
            )
            self._batch_results = []
            self._render_results()
            return
        # scope 与勾选集合完全一致，且每个 ID 都属于已预览白名单。
        scope = set(checked)
        choices: dict[str, Optional[dict[str, str]]] = {}
        for sid in scope:
            # 仅当前打开明细的记录携带逐行裁决；其余沿用服务默认规则。
            decisions = self._collect_decisions(sid)
            choices[sid] = decisions or None
        results = self._svc.confirm_batch(choices, scope=scope)
        self._batch_results = []
        for item in results:
            view = self._scans.get(item.get("scan_id", ""), {})
            self._batch_results.append({
                "book_id": view.get("book_id", ""),
                "ok": bool(item.get("ok")),
                "outcome": item.get("outcome", ""),
                "reason": item.get("reason", ""),
                "changed": bool(item.get("changed")),
            })
        self._render_results()
        self.refresh()

    def _on_cancel(self) -> None:
        if not self._action_allowed(Scope.SINGLE):
            self.status_label.setText("受控操作当前不可用，已拒绝放行。")
            return
        view = self._current_view()
        if view is None:
            return
        res = self._svc.cancel(view["scan_id"], actor="ui")
        self._render_single_result(view, res)
        self.refresh()

    def _on_restore(self) -> None:
        if not self._action_allowed(Scope.SINGLE):
            self.status_label.setText("受控操作当前不可用，已拒绝放行。")
            return
        view = self._current_view()
        if view is None:
            return
        res = self._svc.restore(view["scan_id"], actor="ui")
        self._render_single_result(view, res)
        self.refresh()

    # ------------------------------------------------------------------ 隐私 / 刷新约定

    def refresh_presentation(self) -> None:
        """隐私模式 / 准入结论变化后刷新当前明细与记录列表（既有页面约定）。"""
        self._apply_action_states()
        if self._current_id and self._current_id in self._scans:
            self._load_preview(self._current_id)
        self._render_results()

    # ---- 对外只读测试钩子（不触发任何写库）----

    def has_service(self) -> bool:
        return self._svc is not None

    def current_scan_id(self) -> Optional[str]:
        return self._current_id

    def previewed_scan_ids(self) -> set[str]:
        """当前已成功加载预览的 scan_id 集合（只读测试钩子，不触发写库）。"""
        return set(self._previewed)

    def batch_results(self) -> list[dict[str, Any]]:
        return list(self._batch_results)

    def scan_count(self) -> int:
        return len(self._scans)
