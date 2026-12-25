"""规则识别与只读诊断预览页（NCM2-P1-B 方案 B）。

真实用户入口：选择隔离样例文本或选定本地资料（只读读取）后，调用规则诊断服务，
展示规则命中、广告疑点、置信度、文本位置、上下文及标签 / 简介 / 书名候选。

只读边界（严格保持）：
- 只调用规则引擎与诊断服务的只读方法；不写库、不写文件、不触发云端取回 / 上传 / 对账；
- 诊断结果中的候选 / 建议均为只读线索，不回填书目、不自动裁决；
- 所有展示文本经既有 ``redact_extended`` 脱敏；隐私模式下经 ``PresentationController``
  占位；不把原始账号、完整路径、敏感原文旁路到日志。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...rules.service import RuleDiagnosisService
from ...security.redact_ext import redact_extended

_ISSUE_COLUMNS = ("行号", "规则", "置信度", "命中行", "上下文")


class RulesDiagnosisPage(QWidget):
    """规则识别与只读诊断预览页。"""

    def __init__(
        self,
        diagnosis_service: RuleDiagnosisService | None = None,
        parent: QWidget | None = None,
        presentation: object | None = None,
    ) -> None:
        super().__init__(parent)
        self._svc = diagnosis_service or RuleDiagnosisService()
        self._pres = presentation
        self._last_result: dict = {}

        self._build_ui()
        self.refresh_presentation()

    # ---- 界面 ----

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        notice = QLabel("只读诊断：仅定位规则命中与广告疑点，不会修改原始资料、不自动清理。")
        notice.setObjectName("Stat")
        root.addWidget(notice)

        self.version_label = QLabel("")
        self.version_label.setObjectName("Stat")
        root.addWidget(self.version_label)

        form = QFormLayout()
        self.filename_edit = QLineEdit()
        self.filename_edit.setPlaceholderText("文件名（可选，用于书名 / 作者拆分候选）")
        form.addRow("文件名", self.filename_edit)
        root.addLayout(form)

        self.text_edit = QPlainTextEdit()
        self.text_edit.setPlaceholderText("粘贴待诊断的正文样例，或选择本地资料文件…")
        root.addWidget(self.text_edit, stretch=1)

        buttons = QHBoxLayout()
        self.run_text_btn = QPushButton("诊断文本")
        self.run_text_btn.clicked.connect(self._diagnose_text)
        self.choose_file_btn = QPushButton("选择本地资料…")
        self.choose_file_btn.clicked.connect(self._choose_file)
        self.clear_btn = QPushButton("清空")
        self.clear_btn.clicked.connect(self._clear)
        buttons.addWidget(self.run_text_btn)
        buttons.addWidget(self.choose_file_btn)
        buttons.addWidget(self.clear_btn)
        buttons.addStretch(1)
        root.addLayout(buttons)

        self.issues_table = QTableWidget(0, len(_ISSUE_COLUMNS))
        self.issues_table.setHorizontalHeaderLabels(_ISSUE_COLUMNS)
        self.issues_table.verticalHeader().setVisible(False)
        self.issues_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.issues_table.setSelectionMode(QTableWidget.SingleSelection)
        self.issues_table.setAlternatingRowColors(True)
        self.issues_table.setSelectionBehavior(QTableWidget.SelectRows)
        root.addWidget(self.issues_table, stretch=1)

        self.candidate_label = QLabel("")
        self.candidate_label.setWordWrap(True)
        self.candidate_label.setObjectName("Stat")
        root.addWidget(self.candidate_label)

        self.status_label = QLabel("")
        self.status_label.setObjectName("Stat")
        root.addWidget(self.status_label)

    # ---- 展示脱敏 ----

    def _mask(self, value: object) -> str:
        """展示前经扩展脱敏；隐私模式下经 presentation 占位。"""
        text = redact_extended(value)
        if self._pres is not None and self._pres.privacy_enabled:
            return self._pres.error_text(text) or "—"
        return text

    # ---- 诊断动作 ----

    def _diagnose_text(self) -> None:
        text = self.text_edit.toPlainText()
        filename = self.filename_edit.text().strip()
        try:
            result = self._svc.diagnose_text(
                text,
                source_name=filename,
            )
        except Exception as exc:  # noqa: BLE001 - 界面兜底，不崩溃
            self._last_result = {}
            self.issues_table.setRowCount(0)
            self.candidate_label.setText("")
            self.status_label.setText(self._mask(f"诊断异常：{exc}"))
            return
        self._render_result(result)

    def _choose_file(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        path, _ = QFileDialog.getOpenFileName(self, "选择本地资料（只读诊断）")
        if not path:
            return
        try:
            result = self._svc.diagnose_file(path)
        except Exception as exc:  # noqa: BLE001
            self._last_result = {}
            self.issues_table.setRowCount(0)
            self.candidate_label.setText("")
            self.status_label.setText(self._mask(f"读取失败：{exc}"))
            return
        self.filename_edit.setText(path.rsplit("/", 1)[-1])
        self._render_result(result)

    def _clear(self) -> None:
        self.text_edit.clear()
        self.filename_edit.clear()
        self._last_result = {}
        self.issues_table.setRowCount(0)
        self.candidate_label.setText("")
        self.status_label.setText("")
        self.version_label.setText("")

    # ---- 结果渲染 ----

    def _render_result(self, result: dict) -> None:
        self._last_result = result
        self.version_label.setText(
            f"规则版本：{self._mask(result.get('rule_set_version', ''))}"
            f"　摘要：{self._mask(result.get('rule_digest', ''))}"
        )

        if result.get("read_error"):
            self.issues_table.setRowCount(0)
            self.candidate_label.setText("")
            self.status_label.setText(self._mask(f"读取失败：{result['read_error']}"))
            return

        issues = list(result.get("body_issues", []))
        head = list(result.get("head_issues", []))
        self.issues_table.setRowCount(0)
        for issue in issues:
            self._add_issue_row(issue)
        for issue in head:
            self._add_issue_row(issue)

        if not issues and not head:
            self.status_label.setText("未发现规则命中的广告 / 引流疑点。")
        else:
            self.status_label.setText(f"共 {len(issues) + len(head)} 条疑点。")

        self._render_candidates(result.get("suggestion", {}))

    def _add_issue_row(self, issue: dict) -> None:
        row = self.issues_table.rowCount()
        self.issues_table.insertRow(row)
        values = (
            str(issue.get("line_no", "")),
            self._mask(issue.get("rule", "")),
            self._mask(issue.get("confidence", "")),
            self._mask(issue.get("line", "")),
            self._mask(issue.get("context", "")),
        )
        for col, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            self.issues_table.setItem(row, col, item)

    def _render_candidates(self, suggestion: dict) -> None:
        if not suggestion:
            self.candidate_label.setText("")
            return
        title = suggestion.get("title", {})
        author = suggestion.get("author", {})
        platform = suggestion.get("platform", {})
        tags = suggestion.get("tags", {})
        summary_diag = suggestion.get("summary_diagnosis", {})

        lines = [
            f"书名候选：{self._mask(title.get('candidate', '')) or '—'}",
            f"作者候选：{self._mask(author.get('candidate', '')) or '—'}",
            f"来源平台：{self._mask(platform.get('normalized', '')) or '—'}",
            f"标签：{self._mask(tags.get('raw', '')) or '—'}",
            f"简介疑似广告：{'是' if summary_diag.get('suspected_ad') else '否'}",
        ]
        self.candidate_label.setText("\n".join(lines))

    # ---- 隐私刷新约定 ----

    def refresh_presentation(self) -> None:
        """隐私模式切换后刷新展示（既有页面约定）。"""
        if self._last_result:
            self._render_result(self._last_result)
