"""待整理页（第一批）：由 ``PendingService`` 驱动的独立一级页签。

- 列表、原因 / 完结筛选、版本对比线索均读取隔离库真实数据，不使用静态演示数据；
- 确认 / 候选决议为本地元数据写，审计前置由服务层兜底：审计不可用时阻断，页面不
  伪造成功；异常在界面内兜底展示，不抛到主窗口外；
- 保留用户对重复项 / 版本选择 / 冲突处理的决定：候选未人工决议前保持 pending，
  页面不自动合并、不自动覆盖、不自动选定版本。

本批不提供：一键定版、整组拆书、同名跨书判定、本地优先记忆（见功能映射表
「待后续整合」）。
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ...library import models, reasons
from ...library.pending_service import PendingDeniedError, PendingService

_ROLE_BOOK_ID = Qt.UserRole + 1
_ROLE_CANDIDATE_ID = Qt.UserRole + 2

_ACTOR = "ui-local"

_REASON_OPTIONS = (
    ("全部原因", None),
    (models.PENDING_REASON_CANDIDATE, models.PENDING_REASON_CANDIDATE),
    (models.PENDING_REASON_AUTHOR, models.PENDING_REASON_AUTHOR),
    (models.PENDING_REASON_COMPLETION, models.PENDING_REASON_COMPLETION),
    (models.PENDING_REASON_TITLE, models.PENDING_REASON_TITLE),
    (models.PENDING_REASON_OTHER, models.PENDING_REASON_OTHER),
)

#: 九类归类只读筛选（由结构化标记派生，不落库；与服务层 reason_categories 同源）。
_CATEGORY_OPTIONS: tuple[tuple[str, str | None], ...] = (
    ("全部归类", None),
    *[(cat, cat) for cat in reasons.ORDER],
)


class PendingPage(QWidget):
    """待整理独立页签；数据来自注入的 ``PendingService``。"""

    pending_changed = Signal()

    def __init__(
        self,
        service: PendingService,
        scan_service: object | None = None,
        parent: QWidget | None = None,
        presentation: object | None = None,
        preview_service: object | None = None,
    ) -> None:
        super().__init__(parent)
        self._svc = service
        self._scan_service = scan_service
        self._pres = presentation
        self._preview_service = preview_service
        self._items: list[models.PendingItem] = []
        self._selected_book_id = ""
        self._build_ui()
        self.refresh()

    # ---- 界面搭建 ----

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        title = QLabel("待整理")
        title.setObjectName("Title")
        root.addWidget(title)

        bar = QHBoxLayout()
        bar.setSpacing(8)

        self.reason_combo = QComboBox()
        for label, value in _REASON_OPTIONS:
            self.reason_combo.addItem(label, value)
        self.reason_combo.currentIndexChanged.connect(self.refresh)
        bar.addWidget(self.reason_combo)

        self.category_combo = QComboBox()
        for label, value in _CATEGORY_OPTIONS:
            self.category_combo.addItem(label, value)
        self.category_combo.currentIndexChanged.connect(self.refresh)
        bar.addWidget(self.category_combo)

        self.completion_combo = QComboBox()
        self.completion_combo.addItem("完结：全部", None)
        for value in models.COMPLETION_VALUES:
            self.completion_combo.addItem(f"完结：{value}", value)
        self.completion_combo.currentIndexChanged.connect(self.refresh)
        bar.addWidget(self.completion_combo)

        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.clicked.connect(self.refresh)
        bar.addWidget(self.refresh_btn)
        bar.addStretch(1)
        root.addLayout(bar)

        action_bar = QHBoxLayout()
        self.confirm_btn = QPushButton("确认选中")
        self.confirm_btn.clicked.connect(self._on_confirm_selected)
        self.same_btn = QPushButton("候选：确认为同书")
        self.same_btn.clicked.connect(lambda: self._on_resolve(models.CANDIDATE_DECISION_SAME))
        self.different_btn = QPushButton("候选：确认为不同书")
        self.different_btn.clicked.connect(lambda: self._on_resolve(models.CANDIDATE_DECISION_DIFFERENT))
        action_bar.addWidget(self.confirm_btn)
        action_bar.addWidget(self.same_btn)
        action_bar.addWidget(self.different_btn)

        self.completion_target = QComboBox()
        for value in (models.COMPLETION_FINISHED, models.COMPLETION_UNFINISHED):
            self.completion_target.addItem(f"完结：{value}", value)
        self.completion_btn = QPushButton("确认完结状态")
        self.completion_btn.clicked.connect(self._on_confirm_completion)
        action_bar.addWidget(self.completion_target)
        action_bar.addWidget(self.completion_btn)
        if self._scan_service is not None:
            self.scan_btn = QPushButton("完结扫描建议（只读）")
            self.scan_btn.clicked.connect(self._on_scan_suggestions)
            action_bar.addWidget(self.scan_btn)
        action_bar.addStretch(1)
        root.addLayout(action_bar)

        self.status_label = QLabel("")
        self.status_label.setObjectName("Stat")
        root.addWidget(self.status_label)

        splitter = QSplitter(Qt.Vertical)
        self.list_widget = QListWidget()
        self.list_widget.itemClicked.connect(self._on_item_clicked)
        splitter.addWidget(self.list_widget)

        self.version_widget = QListWidget()
        self.version_widget.setObjectName("PendingVersionList")
        splitter.addWidget(self.version_widget)

        self.scan_widget = QListWidget()
        self.scan_widget.setObjectName("PendingScanList")
        splitter.addWidget(self.scan_widget)

        self.preview_view = QTextEdit()
        self.preview_view.setObjectName("PendingPreviewView")
        self.preview_view.setReadOnly(True)
        self.preview_view.setMaximumHeight(180)
        splitter.addWidget(self.preview_view)

        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setStretchFactor(2, 2)
        splitter.setStretchFactor(3, 2)
        root.addWidget(splitter, stretch=1)

    # ---- 数据刷新 ----

    def refresh(self) -> None:
        """按筛选条件重读隔离库；读取失败展示错误状态，不伪造空成功。"""
        reason = self.reason_combo.currentData()
        completion = self.completion_combo.currentData()
        category = self.category_combo.currentData()
        try:
            self._items = self._svc.list_pending(reason=reason, completion=completion)
        except Exception as exc:  # noqa: BLE001 - 界面兜底
            self._items = []
            self._selected_book_id = ""
            self.list_widget.clear()
            self.version_widget.clear()
            self.scan_widget.clear()
            detail = str(exc)
            self.status_label.setText(f"读取待整理失败：{self._pres_error_text(detail)}")
            self._render_preview_failure(detail)
            return

        if category is not None:
            self._items = [i for i in self._items if category in i.reason_categories]

        prior = self._selected_book_id
        self._render()
        row = next(
            (self.list_widget.item(i) for i in range(self.list_widget.count())
             if self.list_widget.item(i).data(_ROLE_BOOK_ID) == prior),
            None,
        )
        if row is not None:
            self.list_widget.setCurrentRow(self.list_widget.row(row))
        self._on_item_clicked(row)

    def _render(self) -> None:
        self.list_widget.clear()
        self.version_widget.clear()
        self.scan_widget.clear()
        self.preview_view.clear()
        if not self._items:
            self.status_label.setText("暂无待整理资料")
            self._set_resolve_enabled(False)
            return

        for item in self._items:
            line = f"{item.title or '（无名）'}　｜　作者：{item.author or '待补'}　｜　" \
                   f"完结：{item.completion}　｜　原因：{'、'.join(item.reasons)}"
            if item.reason_categories:
                line += f"　｜　归类：{'、'.join(item.reason_categories)}"
            row = QListWidgetItem(line)
            row.setData(_ROLE_BOOK_ID, item.book_id)
            row.setData(_ROLE_CANDIDATE_ID, item.candidate.candidate_id if item.candidate else "")
            row.setFlags(row.flags() | Qt.ItemIsUserCheckable)
            row.setCheckState(Qt.Unchecked)
            self.list_widget.addItem(row)

        self.status_label.setText(f"共 {len(self._items)} 条待整理")
        self._set_resolve_enabled(self._selected_has_candidate())

    # ---- 交互 ----

    def _checked_book_ids(self) -> list[str]:
        ids: list[str] = []
        for i in range(self.list_widget.count()):
            row = self.list_widget.item(i)
            if row.checkState() == Qt.Checked:
                ids.append(str(row.data(_ROLE_BOOK_ID)))
        return ids

    def _selected_row(self) -> Optional[QListWidgetItem]:
        return self.list_widget.currentItem()

    def _selected_has_candidate(self) -> bool:
        row = self._selected_row()
        return bool(row is not None and row.data(_ROLE_CANDIDATE_ID))

    def _set_resolve_enabled(self, enabled: bool) -> None:
        self.same_btn.setEnabled(enabled)
        self.different_btn.setEnabled(enabled)

    def _on_item_clicked(self, row: Optional[QListWidgetItem]) -> None:
        self.version_widget.clear()
        self._set_resolve_enabled(self._selected_has_candidate())
        if row is None:
            self._selected_book_id = ""
            self._render_preview("")
            return
        book_id = str(row.data(_ROLE_BOOK_ID))
        self._selected_book_id = book_id
        try:
            versions = self._svc.list_versions_for(book_id)
            files = next(
                (i.files for i in self._items if i.book_id == book_id), ()
            )
        except Exception as exc:  # noqa: BLE001
            self.version_widget.addItem(f"读取版本对比失败：{exc}")
            self._render_preview(book_id)
            return
        if not versions and not files:
            self.version_widget.addItem("暂无版本 / 文件线索")
            self._render_preview(book_id)
            return
        for v in versions:
            self.version_widget.addItem(
                f"[版本·{v.status}/{v.relation}] 大小 {v.size} B　字数 {v.chars}　"
                f"章节 {v.chapter_count}　末章：{v.last_chapter or '—'}　"
                f"指纹 {v.sha256[:12]}　{v.original_name}"
            )
        for f in files:
            self.version_widget.addItem(
                f"[文件] 大小 {f.size} B　字数 {f.chars}　章节 {f.chapter_count}　"
                f"末章：{f.last_chapter or '—'}　{f.original_name}"
            )
        self._render_preview(book_id)

    def _render_preview(self, book_id: str | None) -> None:
        """渲染选中条目的本地正文首尾样例（只读，不回写库、不动文件）。

        隐私模式沿用详情页口径：不取回、不渲染正文样例 / 路径 / 原始错误；
        归档包内条目预览、手动编码切换不在本批范围。
        """
        if self._preview_service is None:
            self.preview_view.setPlainText("正文预览未接入")
            return
        if not book_id:
            self.preview_view.setPlainText("（未选择资料）")
            return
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

    def _render_preview_failure(self, note: str) -> None:
        """读取待整理失败时清空旧正文预览，不留存上一次选择的正文 / 路径。

        隐私模式：统一显示隐藏提示，不带正文、文件名、路径或原始异常详情；
        非隐私模式：显示明确读取失败状态，旧预览内容不保留。
        """
        if self._preview_service is None:
            self.preview_view.setPlainText("正文预览未接入")
            return
        if self._pres is not None and self._pres.privacy_enabled:
            self.preview_view.setPlainText(self._pres.preview_hidden())
            return
        self.preview_view.setPlainText(self._pres_error_text(note))

    def _pres_error_text(self, detail: str) -> str:
        if self._pres is not None:
            return self._pres.error_text(detail)
        return detail or "读取失败"

    def _on_confirm_selected(self) -> None:
        book_ids = self._checked_book_ids()
        if not book_ids:
            self.status_label.setText("请先勾选要确认的条目")
            return
        try:
            results = self._svc.confirm_books(book_ids, actor=_ACTOR)
        except PendingDeniedError as exc:
            self.status_label.setText(f"操作被安全门禁阻断：{exc}")
            return
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"确认失败：{exc}")
            return
        failed = [r for r in results if not r.get("ok")]
        if failed:
            self.status_label.setText(f"部分条目未确认：{failed[0].get('reason', '')}")
        else:
            self.status_label.setText(f"已确认 {len(results)} 条；未消除原因的条目仍保留待整理")
        self.pending_changed.emit()
        self.refresh()

    def _on_confirm_completion(self) -> None:
        """把选中条目的完结状态经受控写回链路落库；失败不伪报成功。"""
        book_id = self._selected_book_id
        if not book_id:
            self.status_label.setText("请先在列表中选择要确认完结状态的条目")
            return
        completion = str(self.completion_target.currentData())
        try:
            result = self._svc.confirm_completion(book_id, completion, actor=_ACTOR)
        except PendingDeniedError as exc:
            self.status_label.setText(f"操作被安全门禁阻断：{exc}")
            return
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"完结状态确认失败：{exc}")
            return
        if not result.get("ok"):
            self.status_label.setText(f"完结状态未确认：{result.get('reason', '')}")
            return
        residual = "；未消除其他原因的条目仍保留待整理" if result.get("needs_confirm") else ""
        self.status_label.setText(f"完结状态已记为 {result.get('completion')}{residual}")
        self.pending_changed.emit()
        self.refresh()

    def _on_scan_suggestions(self) -> None:
        """只读完结扫描建议：展示建议、命中信号、证据位置与未知原因，不写回元数据。"""
        self.scan_widget.clear()
        if self._scan_service is None:
            return
        try:
            results = self._scan_service.scan()
        except Exception as exc:  # noqa: BLE001 - 界面兜底
            self.scan_widget.addItem(f"扫描失败：{exc}")
            return
        if not results:
            self.scan_widget.addItem("暂无待扫描资料")
            return
        for r in results:
            line = f"[{r.suggestion}] {r.title or '（无名）'}　｜　信号：{r.matched_signal or '—'}"
            if r.evidence_location:
                line += f"　｜　位置：{r.evidence_location}"
            if r.reason:
                line += f"　｜　原因：{r.reason}"
            self.scan_widget.addItem(line)

    def _on_resolve(self, decision: str) -> None:
        row = self._selected_row()
        candidate_id = "" if row is None else str(row.data(_ROLE_CANDIDATE_ID))
        if not candidate_id:
            self.status_label.setText("当前条目没有待决议候选")
            return
        try:
            self._svc.resolve_candidate(candidate_id, decision, actor=_ACTOR)
        except PendingDeniedError as exc:
            self.status_label.setText(f"操作被安全门禁阻断：{exc}")
            return
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"候选决议失败：{exc}")
            return
        self.status_label.setText("候选决议已登记，未自动合并两本资料")
        self.pending_changed.emit()
        self.refresh()

    def refresh_presentation(self) -> None:
        """隐私 / 准入结论变化后由主窗口触发刷新。"""
        self.refresh()
