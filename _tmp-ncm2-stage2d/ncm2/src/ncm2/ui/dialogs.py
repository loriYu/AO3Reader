"""整理操作对话框（批次 B5）：单条编辑预览 / 确认、批量整理预览。

口径：
- 表单取值只来自已核实的可编辑字段（``writer.editable_fields()``）；
- 预览与写回都经 ``LibraryWriter`` 编排；对话框不直连数据库会话、不自行签发许可；
- 预览阶段不落库；确认后才经入口写回；失败展示具体原因，不显示虚假成功。
"""

from __future__ import annotations

from typing import Any, Callable, Sequence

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
    CHANGE_OK,
    CHANGE_SKIPPED,
    OP_BATCH_COMPLETION,
    OP_BATCH_RATING,
    OP_BATCH_TAGS,
)
from ..library.tags import normalize_tags_text, tags_to_text, parse_tags
from ..library.validation import MANUAL_RATING_VALUES
from ..library.writer import LibraryWriter

# 分级人工可选档位（排除程序判定的待删候选 1）。
_RATING_LABELS = {0: "未评", 2: "普通", 3: "重点"}


def _draft_view(draft: dict[str, Any]) -> dict[str, Any]:
    """归一化草稿，供「表单当前值 vs 上次预览」一致性比较（不写库）。"""
    tags = normalize_tags_text(str(draft.get("tags") or ""))
    return {
        "title": str(draft.get("title") or "").strip(),
        "author": str(draft.get("author") or "").strip(),
        "completion": str(draft.get("completion") or ""),
        "tags": sorted(tag["t"] for tag in tags),
        "summary": str(draft.get("summary") or "").strip(),
        "rating": int(draft.get("rating") or 0),
    }


def _draft_view_equal(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return _draft_view(left) == _draft_view(right)


class EditBookDialog(QDialog):
    """单条资料编辑：预览差异 → 确认写回。"""

    def __init__(
        self, writer: LibraryWriter, detail: BookDetail, parent: QWidget | None = None,
        on_save: Callable[[str, dict[str, Any], str | None], bool] | None = None,
        presentation: object | None = None,
    ) -> None:
        super().__init__(parent)
        self._writer = writer
        self._detail = detail
        self._pres = presentation
        # 生产形态由外层编排（经可信任务入口登记授权 → 确认入队）；未注入回调时
        # 回退隔离旧链直调 writer，仅用于隔离测试形态兼容。
        self._on_save_callback = on_save
        self._book_id = detail.base.book_id
        # 已确认预览的快照：变更条目 + 预览时的草稿副本 + 乐观并发快照。
        self._last_preview: BookChange | None = None
        self._preview_draft: dict[str, Any] | None = None
        self.setWindowTitle("编辑资料")
        self.resize(460, 520)
        self._build_ui()
        self._fill_form()
        # 表单回填完成后再挂失效信号，避免初始化阶段误触发。
        self._connect_invalidate()
        self.save_btn.setEnabled(False)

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

    def _connect_invalidate(self) -> None:
        """表单任一取值改动，即作废上一次预览，要求重新预览。"""
        self.title_edit.textChanged.connect(self._invalidate_preview)
        self.author_edit.textChanged.connect(self._invalidate_preview)
        self.completion_combo.currentIndexChanged.connect(self._invalidate_preview)
        self.tags_edit.textChanged.connect(self._invalidate_preview)
        self.rating_combo.currentIndexChanged.connect(self._invalidate_preview)
        self.summary_edit.textChanged.connect(self._invalidate_preview)

    def _invalidate_preview(self) -> None:
        """清除已确认预览；表单改动 / 保存被拒后都回到「待预览」状态。"""
        self._clear_saved_preview()
        self.preview_list.clear()
        self.preview_label.setText("表单已改动，请重新预览")
        self.save_btn.setEnabled(False)

    def _clear_saved_preview(self) -> None:
        """仅清除已固化预览快照，不动预览列表与标签文案（供 invalid / 不存在分支保留提示）。"""
        self._last_preview = None
        self._preview_draft = None
        self.save_btn.setEnabled(False)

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
            if self._pres is not None and self._pres.privacy_enabled:
                self.preview_label.setText(self._pres.error_text(change.reason))
            else:
                self.preview_label.setText(f"校验未通过：{change.reason}")
            return
        if change.status == "skipped":
            self.preview_label.setText("与当前内容一致，无需修改")
            return
        self.preview_label.setText(f"将修改 {len(change.changes)} 个字段：")
        for c in change.changes:
            if self._pres is not None:
                item_text = f"{c.field}：{self._pres.change_summary(None)}"
            else:
                item_text = f"{c.field}：{c.before!r} → {c.after!r}"
            self.preview_list.addItem(QListWidgetItem(item_text))

    def _on_preview(self) -> None:
        change = self._writer.preview_edit(self._book_id, self._draft())
        self._render_preview(change)
        # 仅有效（可变更 / 无变更）预览才固化；校验失败、记录不存在不构成可保存预览。
        if change.status in (CHANGE_OK, CHANGE_SKIPPED):
            self._last_preview = change
            self._preview_draft = dict(self._draft())
            self.save_btn.setEnabled(change.status == CHANGE_OK)
        else:
            # 校验失败 / 不存在：不固化预览，但保留 _render_preview 写出的提示文案，
            # 不用通用「表单已改动」覆盖脱敏后的错误原因。
            self._clear_saved_preview()

    def _on_save(self) -> None:
        # 闸门 1：必须先主动预览，未预览不得保存。
        if self._last_preview is None or self._preview_draft is None:
            QMessageBox.warning(self, "无法保存", "请先点击「预览」，确认变更后再保存。")
            return
        # 闸门 2：保存时重读当前表单，与上次预览草稿一致才允许写回。
        current = self._draft()
        if not _draft_view_equal(current, self._preview_draft):
            self._invalidate_preview()
            QMessageBox.warning(self, "预览已失效", "表单内容已与上次预览不一致，请重新预览。")
            return
        # 闸门 3：写回只使用已确认预览的草稿与并发快照，不替换为另一份 draft。
        draft = dict(self._preview_draft)
        expected = self._last_preview.expected_updated_at
        if self._on_save_callback is not None:
            try:
                accepted = self._on_save_callback(self._book_id, draft, expected)
            except Exception as exc:  # 授权链路异常：不产生副作用，回到待预览状态
                detail = str(exc) or "授权链路异常，未受理写回"
                if self._pres is not None and self._pres.privacy_enabled:
                    detail = self._pres.error_text(str(exc))
                QMessageBox.warning(self, "保存失败", detail)
                self._invalidate_preview()
                return
            if accepted:
                self.accept()
            else:
                QMessageBox.warning(self, "保存失败", "授权链路未受理本次写回。")
                self._invalidate_preview()
            return
        result = self._writer.apply_edit(
            self._book_id, draft,
            expected_updated_at=expected,
        )
        if result.ok:
            self.accept()
        else:
            detail = result.reason or "未知原因"
            if self._pres is not None and self._pres.privacy_enabled:
                detail = self._pres.error_text(result.reason)
            QMessageBox.warning(self, "保存失败", detail)
            # 并发冲突 / 写入失败后清除旧预览，必须重新预览才能再次保存。
            self._invalidate_preview()


class BatchEditDialog(QDialog):
    """批量整理：选择操作与取值，预览选中资料的差异；确认后由外层提交任务。"""

    OP_COMPLETION = OP_BATCH_COMPLETION
    OP_RATING = OP_BATCH_RATING
    OP_TAGS = OP_BATCH_TAGS

    def __init__(
        self, writer: LibraryWriter, book_ids: Sequence[str], parent: QWidget | None = None,
        presentation: object | None = None,
    ) -> None:
        super().__init__(parent)
        self._writer = writer
        self._book_ids = list(book_ids)
        self._pres = presentation
        # 已确认预览的完整绑定：操作类型 / 取值草稿 / 有效写回范围 / 各条目并发快照。
        self._preview: PreviewResult | None = None
        self._preview_op: str | None = None
        self._preview_draft: dict[str, Any] | None = None
        self._preview_ids: list[str] | None = None
        self._preview_all_ids: list[str] | None = None
        self._preview_scope: dict[str, str] | None = None
        self.setWindowTitle("批量整理")
        self.resize(520, 520)
        self._build_ui()
        self.confirm_btn.setEnabled(False)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        top = QHBoxLayout()
        if self._pres is not None:
            self.selection_label = QLabel("已选资料")
        else:
            self.selection_label = QLabel(f"已选 {len(self._book_ids)} 本资料")
        top.addWidget(self.selection_label)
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
        self._connect_invalidate()

    def _on_op_changed(self) -> None:
        op = self.op_combo.currentData()
        self.completion_combo.setVisible(op == self.OP_COMPLETION)
        self.rating_combo.setVisible(op == self.OP_RATING)
        self.tags_edit.setVisible(op == self.OP_TAGS)
        # 操作类型切换即作废上一次批量预览。
        self._invalidate_preview()

    def _connect_invalidate(self) -> None:
        """取值改动即作废上一次批量预览（操作类型切换由 _on_op_changed 处理）。"""
        self.completion_combo.currentIndexChanged.connect(self._invalidate_preview)
        self.rating_combo.currentIndexChanged.connect(self._invalidate_preview)
        self.tags_edit.textChanged.connect(self._invalidate_preview)

    def _invalidate_preview(self) -> None:
        self._preview = None
        self._preview_op = None
        self._preview_draft = None
        self._preview_ids = None
        self._preview_all_ids = None
        self._preview_scope = None
        preview_list = getattr(self, "preview_list", None)
        if preview_list is not None:
            preview_list.clear()
        label = getattr(self, "preview_label", None)
        if label is not None:
            label.setText("内容已改动，请重新预览")
        confirm_btn = getattr(self, "confirm_btn", None)
        if confirm_btn is not None:
            confirm_btn.setEnabled(False)

    def _draft(self) -> dict[str, Any]:
        op = self.op_combo.currentData()
        if op == self.OP_COMPLETION:
            return {"completion": self.completion_combo.currentData()}
        if op == self.OP_RATING:
            return {"rating": int(self.rating_combo.currentData())}
        return {"tags": self.tags_edit.text()}

    def _on_preview(self) -> None:
        op = self.op_combo.currentData()
        draft = self._draft()
        ids = list(self._book_ids)
        result = self._writer.preview_batch(ids, op, draft)
        self.preview_list.clear()
        for entry in result.entries:
            if self._pres is not None:
                label = self._pres.mask_label(entry.title or entry.book_id)
                line = f"[{entry.status}] {label}"
                if entry.changes:
                    line += "：" + "、".join(f"{c.field}" for c in entry.changes)
                # 校验原因仅在隐私关闭（保留诊断）时追加；隐私开启不进预览行旁路。
                if not self._pres.privacy_enabled and entry.reason:
                    line += f"（{entry.reason}）"
            else:
                line = f"[{entry.status}] {entry.title or entry.book_id}"
                if entry.changes:
                    line += "：" + "、".join(f"{c.field}" for c in entry.changes)
                if entry.reason:
                    line += f"（{entry.reason}）"
            self.preview_list.addItem(QListWidgetItem(line))
        if self._pres is not None:
            self.preview_label.setText(self._pres.stat_line(result.total))
        else:
            self.preview_label.setText(
                f"共 {result.total} 条：可变更 {result.ok_count}，"
                f"无效 {result.invalid_count}，不存在 {result.not_found_count}"
            )
        # 有可变更条目才固化为可确认预览。写回范围白名单只收预览状态为有效
        # （CHANGE_OK）的条目；不存在 / 无效 / 无变化对象不进入实际写回范围。
        if result.ok_count > 0:
            scope = {
                e.book_id: e.expected_updated_at
                for e in result.entries
                if e.status == CHANGE_OK
            }
            self._preview = result
            self._preview_op = op
            self._preview_draft = dict(draft)
            self._preview_all_ids = ids
            self._preview_ids = list(scope)
            self._preview_scope = scope
            self.confirm_btn.setEnabled(True)
        else:
            self._invalidate_preview()

    def _on_confirm(self) -> None:
        # 闸门 1：必须先主动预览。
        if self._preview is None or self._preview_op is None or self._preview_draft is None:
            QMessageBox.information(self, "无可执行变更", "请先预览，确认变更后再提交任务。")
            return
        # 闸门 2：确认时核对当前操作 / 取值 / 选中对象与预览完全一致。
        current_op = self.op_combo.currentData()
        current_draft = self._draft()
        current_ids = list(self._book_ids)
        if (
            current_op != self._preview_op
            or not _draft_view_equal(current_draft, self._preview_draft)
            or current_ids != self._preview_all_ids
        ):
            self._invalidate_preview()
            QMessageBox.warning(self, "预览已失效", "操作 / 取值 / 选中对象已与预览不一致，请重新预览。")
            return
        if self._preview.ok_count == 0:
            QMessageBox.information(self, "无可执行变更", "没有可执行的有效变更，未提交任务。")
            return
        self.accept()

    def result_values(self) -> tuple[str, dict[str, Any], list[str], dict[str, Any]]:
        # 只返回已确认预览的有效写回范围与快照，任务不得使用表单当前值另组 draft。
        return (
            self._preview_op,
            dict(self._preview_draft or {}),
            list(self._preview_ids or []),
            dict(self._preview_scope or {}),
        )
