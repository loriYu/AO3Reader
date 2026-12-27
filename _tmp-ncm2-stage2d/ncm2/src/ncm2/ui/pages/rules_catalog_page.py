"""规则内置规则只读浏览页（D8-5-R2，P12 浏览先行只读部分）。

数据来源全部为代码内建常量，分两个互不混淆的规则集：

- **诊断规则集**（``rules/constants.py``）：文件名 / 章节清理正则规则与版本标记词典，
  供只读诊断与候选建议使用；
- **正文清洗规则集**（``library/clean_service.py``）：入库排版规整规则名清单与摘要，
  动作简述对应 ``library/ingest/clean.py`` 既有行为。

只读边界（严格保持）：

- 不读数据库、不读文件、不触发清洗任务、不发云端取回 / 上传 / 对账；
- 不提供规则增删改、启停、优先级调整、导入导出、正则测试实验室入口；
- 不列出或伪造 NCM1 广告词、用户规则或本版本不存在的规则表达式 / 描述；
- 展示文本经既有 ``redact_extended`` 脱敏，隐私模式下经 ``PresentationController`` 占位。
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFormLayout,
    QGroupBox,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...library import clean_service
from ...rules import constants
from ...security.redact_ext import redact_extended

_RULE_COLUMNS = ("名称", "ID", "作用对象", "启用", "优先级", "表达式")
_CLEAN_COLUMNS = ("规则名", "动作简述")

_TARGET_LABELS = (
    ("filename", "文件名"),
    ("chapter", "章节"),
)

_LEXICON_LABELS = (
    ("version", "版本信息"),
    ("status", "作品状态"),
    ("quality", "文件质量"),
)

#: 正文清洗规则名 → 动作简述；简述对应 ``library/ingest/clean.py`` 既有行为。
#: 规则名以 ``clean_service.RULE_SET_RULES`` 为准；未收录的规则名标“未知”，不补造描述。
_CLEAN_RULE_DESCRIPTIONS = {
    "body_line_normalize": "换行归一（CRLF / CR 统一为 LF）",
    "trailing_whitespace": "行尾空白裁剪",
    "blank_line_compress": "连续空行压缩、首尾空行剥离",
    "summary_collapse": "简介空白压缩并截断到简介列宽",
}


def _target_label(value: object) -> str:
    text = str(value or "")
    for code, label in _TARGET_LABELS:
        if code == text:
            return label
    return text


def _lexicon_label(category: str) -> str:
    for code, label in _LEXICON_LABELS:
        if code == category:
            return label
    return category


def _build_catalog() -> dict[str, Any]:
    """从代码内建常量组装只读目录；不构造 Mock 规则表。

    规则 / 词典条目严格保留常量原始声明顺序；摘要由对应常量侧实际计算，
    本函数不重排规则名再生成或展示摘要。
    """
    diagnosis_rules = [
        {
            "id": str(rule.get("id", "")),
            "name": str(rule.get("name", "")),
            "target": _target_label(rule.get("target", "")),
            "enabled": bool(rule.get("enabled", False)),
            "priority": str(rule.get("priority", "")),
            "pattern": str(rule.get("pattern", "")),
        }
        for rule in constants.DEFAULT_RULES
    ]
    diagnosis_lexicon = [
        {
            "category": _lexicon_label(category),
            "words": tuple(str(word) for word in words),
        }
        for category, words in constants.DEFAULT_LEXICON.items()
    ]
    clean_rules = [
        {
            "name": str(rule_name),
            "description": _CLEAN_RULE_DESCRIPTIONS.get(str(rule_name), "未知"),
        }
        for rule_name in clean_service.RULE_SET_RULES
    ]
    return {
        "diagnosis": {
            "version": str(constants.RULE_SET_VERSION),
            "digest": constants.rule_digest(),
            "rules": diagnosis_rules,
            "lexicon": diagnosis_lexicon,
        },
        "clean": {
            "version": str(clean_service.RULE_SET_VERSION),
            "digest": clean_service.rule_digest(),
            "rules": clean_rules,
        },
    }


class RulesCatalogPage(QWidget):
    """内置规则只读浏览独立页签；数据来自内建常量，无仓储 / 文件副作用。"""

    def __init__(
        self,
        parent: QWidget | None = None,
        presentation: object | None = None,
    ) -> None:
        super().__init__(parent)
        self._pres = presentation
        self._catalog: dict[str, Any] = {}
        self._build_ui()
        self.refresh_presentation()

    # ---- 界面 ----

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        notice = QLabel("只读浏览：以下为当前版本内建规则与词典；本页不修改资料、不触发清洗或云端动作。")
        notice.setObjectName("Stat")
        root.addWidget(notice)

        # 诊断规则集
        diag_box = QGroupBox("诊断规则集（识别 / 候选建议）")
        diag_layout = QVBoxLayout(diag_box)
        diag_form = QFormLayout()
        self.diag_version_label = QLabel("")
        self.diag_digest_label = QLabel("")
        diag_form.addRow("规则集版本", self.diag_version_label)
        diag_form.addRow("规则集摘要", self.diag_digest_label)
        diag_layout.addLayout(diag_form)

        self.rule_table = QTableWidget(0, len(_RULE_COLUMNS))
        self.rule_table.setHorizontalHeaderLabels(_RULE_COLUMNS)
        self.rule_table.verticalHeader().setVisible(False)
        self.rule_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.rule_table.setSelectionMode(QTableWidget.NoSelection)
        self.rule_table.setAlternatingRowColors(True)
        diag_layout.addWidget(self.rule_table)

        self.lexicon_layout = QVBoxLayout()
        diag_layout.addLayout(self.lexicon_layout)
        root.addWidget(diag_box)

        # 正文清洗规则集
        clean_box = QGroupBox("正文清洗规则集（入库排版规整）")
        clean_layout = QVBoxLayout(clean_box)
        clean_form = QFormLayout()
        self.clean_version_label = QLabel("")
        self.clean_digest_label = QLabel("")
        clean_form.addRow("规则集版本", self.clean_version_label)
        clean_form.addRow("规则集摘要", self.clean_digest_label)
        clean_layout.addLayout(clean_form)

        self.clean_table = QTableWidget(0, len(_CLEAN_COLUMNS))
        self.clean_table.setHorizontalHeaderLabels(_CLEAN_COLUMNS)
        self.clean_table.verticalHeader().setVisible(False)
        self.clean_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.clean_table.setSelectionMode(QTableWidget.NoSelection)
        self.clean_table.setAlternatingRowColors(True)
        clean_layout.addWidget(self.clean_table)
        root.addWidget(clean_box)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setObjectName("Stat")
        root.addWidget(self.status_label)

        footer = QLabel("规则增删改 / 启停 / 导入导出 / 正则测试实验室属后续后置批次，本页不提供入口。")
        footer.setObjectName("Stat")
        root.addWidget(footer)

    # ---- 数据 ----

    def _mask(self, value: object) -> str:
        text = redact_extended(value)
        if self._pres is not None and self._pres.privacy_enabled:
            return self._pres.error_text(text) or "—"
        return text

    def _clear_lexicon_rows(self) -> None:
        while self.lexicon_layout.count():
            item = self.lexicon_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def refresh_presentation(self) -> None:
        """重读内建常量并渲染；读取 / 组装失败展示错误态，不补造默认规则。"""
        try:
            self._catalog = _build_catalog()
        except Exception as exc:  # 常量读取 / 组装异常统一兜底，不崩溃、不伪造空成功
            self._catalog = {}
            self.rule_table.setRowCount(0)
            self.clean_table.setRowCount(0)
            self._clear_lexicon_rows()
            self.status_label.setText(self._mask(f"读取内置规则失败：{exc}"))
            return
        self._render()

    def _render(self) -> None:
        diag = self._catalog.get("diagnosis", {})
        clean = self._catalog.get("clean", {})

        self.diag_version_label.setText(self._mask(diag.get("version", "未知")))
        self.diag_digest_label.setText(self._mask(diag.get("digest", "未知")))
        self.rule_table.setRowCount(0)
        for rule in diag.get("rules", []):
            row = self.rule_table.rowCount()
            self.rule_table.insertRow(row)
            values = (
                self._mask(rule["name"]),
                self._mask(rule["id"]),
                self._mask(rule["target"]),
                "启用" if rule["enabled"] else "停用",
                self._mask(rule["priority"]),
                self._mask(rule["pattern"]),
            )
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.rule_table.setItem(row, col, item)

        lexicon = diag.get("lexicon", [])
        self._clear_lexicon_rows()
        for entry in lexicon:
            row = QLabel(
                f"{self._mask(entry['category'])}：{self._mask('、'.join(entry['words']))}"
            )
            row.setWordWrap(True)
            self.lexicon_layout.addWidget(row)

        self.clean_version_label.setText(self._mask(clean.get("version", "未知")))
        self.clean_digest_label.setText(self._mask(clean.get("digest", "未知")))
        self.clean_table.setRowCount(0)
        for rule in clean.get("rules", []):
            row = self.clean_table.rowCount()
            self.clean_table.insertRow(row)
            values = (self._mask(rule["name"]), self._mask(rule["description"]))
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.clean_table.setItem(row, col, item)

        self.status_label.setText(
            f"诊断规则 {len(diag.get('rules', []))} 条；正文清洗规则 {len(clean.get('rules', []))} 条。"
        )
