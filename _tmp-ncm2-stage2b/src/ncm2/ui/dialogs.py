"""整理操作对话框（批次 B5）：单条编辑预览 / 确认、批量整理预览。

口径：
- 表单取值只来自已核实的可编辑字段（``writer.editable_fields()``）；
- 预览与写回都经 ``LibraryWriter`` 编排；对话框不直连数据库会话、不自行签发许可；
- 预览阶段不落库；确认后才经入口写回；失败展示具体原因，不显示虚假成功。
"""

from __future__ import annotations

from typing import Any, Sequence

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..library.models import (
    COMPLETION_VALUES,
    BookDetail,
    BookChange,
    PreviewResult,
    OP_BATCH_COMPLETION,
    OP_BATCH_RATING,
    OP_BATCH_TAGS,
)
from ..library.tags import tags_to_text, parse_tags
from ..library.validation import MANUAL_RATING_VALUES
from ..library.writer import LibraryWriter

# 分级人工可选档位（排除程序判定的待删候选 1）。
_RATING_LABELS = {0: "未评", 2: "普通", 3: "重点"}


class EditBookDialog(QDialog):
    """单条资料编辑：预览差异 → 确认写回。"""

    def __init__(
        self, writer: LibraryWriter, detail: BookDetail, parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._writer = writer
        self._detail = detail
        self._book_id = detail.base.book_id
        self._last_preview: BookChange | None = None
        self.setWindowTitle("编辑资料")
        self.resize(460, 520)
        self._build_ui()
        self._fill_form()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        form = QFormLayout()

        self.title_edit = QLineEdit()
        self.author_edit = QLineEdit()

        self.completion_combo = QComboBox()
        for value in COMPLETION_VALUES:
            self.completion_combo.addItem(value, value)

        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText("用顿号 / 空格分隔，如：日常、古风")

        self.rating_combo = QComboBox()
        for value in MANUAL_RATING_VALUES:
            self.rating_combo.addItem(_RATING_LABELS[value], value)

        self.summary_edit = QPlainTextEdit()
        self.summary_edit.setPlaceholderText("简介")

        form.addRow("标题", self.title_edit)
        form.addRow("作者", self.author_edit)
        form.addRow("完结状态", self.completion_combo)
        form.addRow("标签", self.tags_edit)
        form.addRow("分级", self.rating_combo)
        form.addRow("简介", self.summary_edit)
        root.addLayout(form)

        self.preview_label = QLabel("尚未预览")
        self.preview_label.setWordWrap(True)
        root.addWidget(self.preview_label)

        self.preview_list = QListWidget()
        root.addWidget(self.preview_list, stretch=1)

        buttons = QDialogButtonBox()
        self.preview_btn = buttons.addButton("预览", QDialogButtonBox.ActionRole)
        self.save_btn = buttons.addButton("保存", QDialogButtonBox.AcceptRole)
        self.cancel_btn = buttons.addButton("取消", QDialogButtonBox.RejectRole)
        self.preview_btn.clicked.connect(self._on_preview)
        self.save_btn.clicked.connect(self._on_save)
        self.cancel_btn.clicked.connect(self.reject)
        root.addWidget(buttons)

    def _fill_form(self) -> None:
        b = self._detail.base
        self.title_edit.setText(b.title or "")
        self.author_edit.setText(b.author or "")
        self.summary_edit.setPlainText(self._detail.summary or "")
        self.tags_edit.setText(tags_to_text(parse_tags(b.tags)))
        for i in range(self.completion_combo.count()):
            if self.completion_combo.itemData(i) == (b.completion or "未知"):
                self.completion_combo.setCurrentIndex(i)
                break
        for i in range(self.rating_combo.count()):
            if self.rating_combo.itemData(i) == int(b.rating or 0):
                self.rating_combo.setCurrentIndex(i)
                break

    def _draft(self) -> dict[str, Any]:
        return {
            "title": self.title_edit.text(),
            "author": self.author_edit.text(),
            "completion": self.completion_combo.currentData(),
            "tags": self.tags_edit.text(),
            "summary": self.summary_edit.toPlainText(),
            "rating": int(self.rating_combo.currentData()),
        }

    def _render_preview(self, change: BookChange) -> None:
        self.preview_list.clear()
        if change.status == "not_found":
            self.preview_label.setText("资料不存在")
            return
        if change.status == "invalid":
            self.preview_label.setText(f"校验未通过：{change.reason}")
            return
        if change.status == "skipped":
            self.preview_label.setText("与当前内容一致，无需修改")
            return
        self.preview_label.setText(f"将修改 {len(change.changes)} 个字段：")
        for c in change.changes:
            self.preview_list.addItem(QListWidgetItem(f"{c.field}：{c.before!r} → {c.after!r}"))

    def _on_preview(self) -> None:
        change = self._writer.preview_edit(self._book_id, self._draft())
        self._last_preview = change
        self._render_preview(change)

    def _on_save(self) -> None:
        # 保存前再做一次预览核验，避免表单与上次预览不一致直接落库。
        change = self._writer.preview_edit(self._book_id, self._draft())
        if change.status == "invalid":
            QMessageBox.warning(self, "无法保存", "；".join(change.reason and [change.reason] or []))
            return
        if change.status == "not_found":
            QMessageBox.warning(self, "无法保存", "资料不存在")
            return
        if change.status == "skipped":
            self.reject()
            return

        result = self._writer.apply_edit(self._book_id, self._draft())
        if result.ok:
            self.accept()
        else:
            QMessageBox.warning(self, "保存失败", result.reason or "未知原因")


class BatchEditDialog(QDialog):
    """批量整理：选择操作与取值，预览选中资料的差异；确认后由外层提交任务。"""

    OP_COMPLETION = OP_BATCH_COMPLETION
    OP_RATING = OP_BATCH_RATING
    OP_TAGS = OP_BATCH_TAGS

    def __init__(
        self, writer: LibraryWriter, book_ids: Sequence[str], parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._writer = writer
        self._book_ids = list(book_ids)
        self._preview: PreviewResult | None = None
        self.setWindowTitle("批量整理")
        self.resize(520, 520)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel(f"已选 {len(self._book_ids)} 本资料"))
        top.addStretch(1)
        root.addLayout(top)

        form = QFormLayout()
        self.op_combo = QComboBox()
        self.op_combo.addItem("批量改完结状态", self.OP_COMPLETION)
        self.op_combo.addItem("批量改分级", self.OP_RATING)
        self.op_combo.addItem("批量替换标签", self.OP_TAGS)
        self.op_combo.currentIndexChanged.connect(self._on_op_changed)
        form.addRow("操作", self.op_combo)

        self.completion_combo = QComboBox()
        for value in COMPLETION_VALUES:
            self.completion_combo.addItem(value, value)
        self.rating_combo = QComboBox()
        for value in MANUAL_RATING_VALUES:
            self.rating_combo.addItem(_RATING_LABELS[value], value)
        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText("用顿号 / 空格分隔")

        form.addRow("完结状态", self.completion_combo)
        form.addRow("分级", self.rating_combo)
        form.addRow("标签", self.tags_edit)
        root.addLayout(form)
        self._on_op_changed()

        self.preview_label = QLabel("尚未预览")
        self.preview_label.setWordWrap(True)
        root.addWidget(self.preview_label)
        self.preview_list = QListWidget()
        root.addWidget(self.preview_list, stretch=1)

        buttons = QDialogButtonBox()
        self.preview_btn = buttons.addButton("预览", QDialogButtonBox.ActionRole)
        self.confirm_btn = buttons.addButton("确认执行", QDialogButtonBox.AcceptRole)
        self.cancel_btn = buttons.addButton("取消", QDialogButtonBox.RejectRole)
        self.preview_btn.clicked.connect(self._on_preview)
        self.confirm_btn.clicked.connect(self._on_confirm)
        self.cancel_btn.clicked.connect(self.reject)
        root.addWidget(buttons)

    def _on_op_changed(self) -> None:
        op = self.op_combo.currentData()
        self.completion_combo.setVisible(op == self.OP_COMPLETION)
        self.rating_combo.setVisible(op == self.OP_RATING)
        self.tags_edit.setVisible(op == self.OP_TAGS)

    def _draft(self) -> dict[str, Any]:
        op = self.op_combo.currentData()
        if op == self.OP_COMPLETION:
            return {"completion": self.completion_combo.currentData()}
        if op == self.OP_RATING:
            return {"rating": int(self.rating_combo.currentData())}
        return {"tags": self.tags_edit.text()}

    def _on_preview(self) -> None:
        op = self.op_combo.currentData()
        self._preview = self._writer.preview_batch(self._book_ids, op, self._draft())
        self.preview_list.clear()
        for entry in self._preview.entries:
            line = f"[{entry.status}] {entry.title or entry.book_id}"
            if entry.changes:
                line += "：" + "、".join(f"{c.field}" for c in entry.changes)
            if entry.reason:
                line += f"（{entry.reason}）"
            self.preview_list.addItem(QListWidgetItem(line))
        self.preview_label.setText(
            f"共 {self._preview.total} 条：可变更 {self._preview.ok_count}，"
            f"无效 {self._preview.invalid_count}，不存在 {self._preview.not_found_count}"
        )

    def _on_confirm(self) -> None:
        if not self._preview or self._preview.ok_count == 0:
            QMessageBox.information(self, "无可执行变更", "没有可执行的有效变更，未提交任务。")
            return
        self.accept()

    def result_values(self) -> tuple[str, dict[str, Any], list[str]]:
        return self.op_combo.currentData(), self._draft(), self._book_ids
