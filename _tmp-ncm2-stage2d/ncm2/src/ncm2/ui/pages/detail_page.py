"""资料详情页（批次 A4 只读汇总；批次 B5 增加本地编辑入口）。

点击列表条目后展示基础信息汇总；本页展示与编辑请求经信号上交主窗口，
页面本身不直连数据库。字段与取值来自 ``BookDetail``（数据层对齐旧版 ``books`` 表）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...library.models import BookDetail, RATING_LABELS
from ...library.tags import parse_tags, tags_to_text


def _fmt_time(value) -> str:
    if value is None:
        return "—"
    try:
        return value.strftime("%Y-%m-%d %H:%M")
    except (AttributeError, ValueError):
        return str(value)


class DetailPage(QWidget):
    """资料详情页；返回请求通过 ``back_requested`` 发出，编辑请求通过 ``edit_requested``。"""

    back_requested = Signal()
    edit_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._detail: BookDetail | None = None
        self._build_ui()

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

        scroll.setWidget(body)
        root.addWidget(scroll, stretch=1)

    def load_detail(self, detail: BookDetail | None) -> None:
        self._detail = detail
        if detail is None:
            self.title_label.setText("未找到对应资料")
            for label in (self.author_label, self.series_label, self.completion_label,
                          self.rating_label, self.platform_label, self.flags_label,
                          self.tags_label, self.summary_label, self.created_label,
                          self.updated_label):
                label.setText("—")
            return

        b = detail.base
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
