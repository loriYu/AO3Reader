"""动态广告规则词库管理页（C1，隔离库）。

简洁实用的规则维护界面：列表展示用户规则，支持新增 / 编辑 / 启用 / 停用 / 删除。

边界（与任务书、闭环回执一致）：
- 规则只参与只读诊断 / 扫描，本页不提供旧资料重扫、清洗预览、旧资料写回入口；
- 不自动把用户标记的广告片段变成删除规则；
- 所有写入经 :class:`rule_store.AdRuleStore` 落隔离库；异常在界面内兜底展示，不崩溃；
- 展示文本经既有 ``redact_extended`` 脱敏。
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...library import orm
from ...rules.rule_store import AdRuleStore, RuleStoreError, RuleView
from ...security.redact_ext import redact_extended

_COLUMNS = ("名称", "类型", "内容", "范围", "启停", "优先级", "来源", "版本", "反馈")

_TYPE_LABELS = (
    (orm.AD_RULE_TYPE_KEYWORD, "关键词/短语"),
    (orm.AD_RULE_TYPE_REGEX, "正则"),
)
_TARGET_LABELS = (
    (orm.AD_RULE_TARGET_ALL, "全部"),
    (orm.AD_RULE_TARGET_BODY, "正文"),
    (orm.AD_RULE_TARGET_HEAD, "书头"),
    (orm.AD_RULE_TARGET_SUMMARY, "简介"),
)


def _type_label(value: str) -> str:
    for code, label in _TYPE_LABELS:
        if code == value:
            return label
    return value


def _target_label(value: str) -> str:
    for code, label in _TARGET_LABELS:
        if code == value:
            return label
    return value


class _RuleDialog(QDialog):
    """新增 / 编辑规则表单。"""

    def __init__(self, view: Optional[RuleView] = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("编辑规则" if view else "新增规则")
        form = QFormLayout(self)

        self.name_edit = QLineEdit(view.name if view else "")
        self.name_edit.setPlaceholderText("规则名称（可选）")
        form.addRow("名称", self.name_edit)

        self.type_combo = QComboBox()
        for code, label in _TYPE_LABELS:
            self.type_combo.addItem(label, code)
        if view:
            self.type_combo.setCurrentIndex(
                max(0, self.type_combo.findData(view.rule_type))
            )
        form.addRow("类型", self.type_combo)

        self.pattern_edit = QLineEdit(view.pattern if view else "")
        self.pattern_edit.setPlaceholderText("关键词 / 短语，或正则表达式")
        form.addRow("内容", self.pattern_edit)

        self.target_combo = QComboBox()
        for code, label in _TARGET_LABELS:
            self.target_combo.addItem(label, code)
        if view:
            self.target_combo.setCurrentIndex(
                max(0, self.target_combo.findData(view.target))
            )
        form.addRow("范围", self.target_combo)

        self.priority_spin = QSpinBox()
        self.priority_spin.setRange(0, 9999)
        self.priority_spin.setValue(view.priority if view else 100)
        form.addRow("优先级", self.priority_spin)

        self.source_edit = QLineEdit(view.source if view else "manual")
        form.addRow("来源", self.source_edit)

        self.feedback_edit = QLineEdit(view.feedback if view else "")
        self.feedback_edit.setPlaceholderText("误判反馈备注（可选）")
        form.addRow("反馈", self.feedback_edit)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=self
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def payload(self) -> dict[str, object]:
        return {
            "name": self.name_edit.text(),
            "rule_type": self.type_combo.currentData(),
            "pattern": self.pattern_edit.text(),
            "target": self.target_combo.currentData(),
            "priority": self.priority_spin.value(),
            "source": self.source_edit.text(),
            "feedback": self.feedback_edit.text(),
        }


class RulesLibraryPage(QWidget):
    """规则词库管理独立页签；数据来自注入的 :class:`AdRuleStore`。"""

    def __init__(
        self,
        rule_store: AdRuleStore,
        parent: QWidget | None = None,
        presentation: object | None = None,
    ) -> None:
        super().__init__(parent)
        self._store = rule_store
        self._pres = presentation
        self._rows: list[RuleView] = []
        self._build_ui()
        self.refresh()

    # ---- 界面 ----

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        notice = QLabel("规则只参与只读诊断；本页不修改已入库资料，不提供清洗写回。")
        notice.setObjectName("Stat")
        root.addWidget(notice)

        bar = QHBoxLayout()
        self.add_btn = QPushButton("新增")
        self.add_btn.clicked.connect(self._on_add)
        self.edit_btn = QPushButton("编辑")
        self.edit_btn.clicked.connect(self._on_edit)
        self.toggle_btn = QPushButton("启用/停用")
        self.toggle_btn.clicked.connect(self._on_toggle)
        self.delete_btn = QPushButton("删除")
        self.delete_btn.clicked.connect(self._on_delete)
        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.clicked.connect(self.refresh)
        for btn in (self.add_btn, self.edit_btn, self.toggle_btn, self.delete_btn, self.refresh_btn):
            bar.addWidget(btn)
        bar.addStretch(1)
        root.addLayout(bar)

        self.table = QTableWidget(0, len(_COLUMNS))
        self.table.setHorizontalHeaderLabels(_COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setAlternatingRowColors(True)
        root.addWidget(self.table, stretch=1)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setObjectName("Stat")
        root.addWidget(self.status_label)

    def _mask(self, value: object) -> str:
        text = redact_extended(value)
        if self._pres is not None and self._pres.privacy_enabled:
            return self._pres.error_text(text) or "—"
        return text

    # ---- 数据 ----

    def refresh(self) -> None:
        """重读隔离库；读取失败展示错误状态，不伪造空成功。"""
        try:
            self._rows = self._store.list_rules()
        except RuleStoreError as exc:
            self._rows = []
            self.table.setRowCount(0)
            self.status_label.setText(self._mask(f"读取规则词库失败：{exc}"))
            return
        self._render()

    def _render(self) -> None:
        self.table.setRowCount(0)
        for view in self._rows:
            row = self.table.rowCount()
            self.table.insertRow(row)
            values = (
                self._mask(view.name),
                self._mask(_type_label(view.rule_type)),
                self._mask(view.pattern),
                self._mask(_target_label(view.target)),
                "启用" if view.enabled else "停用",
                str(view.priority),
                self._mask(view.source),
                str(view.version),
                self._mask(view.feedback),
            )
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(row, col, item)
        self.status_label.setText(f"共 {len(self._rows)} 条规则")

    def _selected(self) -> Optional[RuleView]:
        row = self.table.currentRow()
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    # ---- 交互 ----

    def _on_add(self) -> None:
        dialog = _RuleDialog(parent=self)
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            self._store.upsert_rule(**dialog.payload())
        except RuleStoreError as exc:
            self.status_label.setText(self._mask(f"保存失败：{exc}"))
            return
        self.refresh()

    def _on_edit(self) -> None:
        view = self._selected()
        if view is None:
            self.status_label.setText("请先选择一条规则")
            return
        dialog = _RuleDialog(view, parent=self)
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            self._store.upsert_rule(rule_id=view.id, **dialog.payload())
        except RuleStoreError as exc:
            self.status_label.setText(self._mask(f"保存失败：{exc}"))
            return
        self.refresh()

    def _on_toggle(self) -> None:
        view = self._selected()
        if view is None:
            self.status_label.setText("请先选择一条规则")
            return
        try:
            self._store.set_enabled(view.id, not view.enabled)
        except RuleStoreError as exc:
            self.status_label.setText(self._mask(f"启停失败：{exc}"))
            return
        self.refresh()

    def _on_delete(self) -> None:
        view = self._selected()
        if view is None:
            self.status_label.setText("请先选择一条规则")
            return
        confirm = QMessageBox.question(
            self, "删除规则", f"确认删除规则「{self._mask(view.name or view.pattern)}」？"
        )
        if confirm != QMessageBox.Yes:
            return
        try:
            self._store.delete_rule(view.id)
        except RuleStoreError as exc:
            self.status_label.setText(self._mask(f"删除失败：{exc}"))
            return
        self.refresh()

    def refresh_presentation(self) -> None:
        """隐私模式切换后刷新展示（既有页面约定）。"""
        self.refresh()
