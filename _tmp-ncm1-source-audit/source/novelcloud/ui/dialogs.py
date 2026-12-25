"""对话框：主密码、书籍详情、待确认（含原文档预览）、输入密码、密码条目编辑。"""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .theme import palette
from ..core.util import human_size
from ..modules.identify import (
    STATUS_COMPLETE_RE,
    STATUS_ONGOING_RE,
    normalize_name_rule,
    preview_name_rule,
    validate_name_rule,
)
from ..modules.library import serial_prefer_old
from ..modules.preview import PREVIEW_ENCODINGS, read_head, readable_files
from ..modules.reasons import ORDER, short_note, summarize
from ..modules.rules import check_pattern


class VaultDialog(QDialog):
    """首次选择加密方式 / 后续解锁；加密库也可在这里一次性切换为免密。"""

    def __init__(self, ctx, parent=None, reason: str = ""):
        super().__init__(parent)
        self.ctx = ctx
        self.create_mode = not ctx.vault.initialized()
        self.setWindowTitle("密码库设置" if self.create_mode else "解锁密码库")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        if self.create_mode:
            text = (
                "密码库用来保存压缩包密码和网盘凭据。\n"
                "默认「不加密」：不设主密码，启动和日常使用都不会再要求解锁。\n"
                "需要时再选「启用主密码加密」：软件不会保存主密码，忘记后无法恢复。"
            )
        else:
            text = (
                "密码库当前使用主密码加密。\n"
                "如果这台电脑只有自己使用，可勾选下方「改为免密模式」，"
                "输入一次当前主密码后，以后不再要求解锁。"
            )
        if reason:
            text = f"{reason}\n\n{text}"
        tip = QLabel(text)
        tip.setWordWrap(True)
        tip.setObjectName("hint")
        layout.addWidget(tip)

        if self.create_mode:
            mode_box = QGroupBox("加密方式")
            mode_layout = QVBoxLayout(mode_box)
            self.no_crypt = QRadioButton("不加密（推荐，本机自用；凭据以明文保存在本机数据库）")
            self.use_crypt = QRadioButton("启用主密码加密（更安全，启动时需解锁）")
            self.no_crypt.setChecked(True)
            mode_layout.addWidget(self.no_crypt)
            mode_layout.addWidget(self.use_crypt)
            layout.addWidget(mode_box)
            self.no_crypt.toggled.connect(self._sync_fields)
        else:
            self.no_crypt = None
            self.use_crypt = None
            self.to_plain = QCheckBox("改为免密模式（输入一次当前主密码后，以后不再要求解锁）")
            self.to_plain.setToolTip("切换后凭据会以明文保存在本机数据库；加密功能仍保留，可随时重新启用。")
            layout.addWidget(self.to_plain)
            self.to_plain.toggled.connect(self._sync_fields)

        form = QFormLayout()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText("至少 6 位")
        form.addRow("主密码" if self.create_mode else "当前主密码", self.password)
        self.confirm = QLineEdit()
        self.confirm.setEchoMode(QLineEdit.Password)
        if self.create_mode:
            self.confirm.setPlaceholderText("再输入一次")
            form.addRow("确认主密码", self.confirm)
        layout.addLayout(form)

        if self.create_mode:
            check = QCheckBox("我已知晓：忘记主密码将无法恢复密码库内容")
            layout.addWidget(check)
            self._check = check
        else:
            self._check = None

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._sync_fields()

    def _sync_fields(self) -> None:
        if self.create_mode:
            encrypt = self.use_crypt.isChecked()
            self.password.setEnabled(encrypt)
            self.confirm.setEnabled(encrypt)
            if self._check is not None:
                self._check.setEnabled(encrypt)
            return
        if getattr(self, "to_plain", None) is not None:
            self.password.setEnabled(True)

    def _on_accept(self) -> None:
        password = self.password.text()
        if self.create_mode:
            if self.no_crypt.isChecked():
                try:
                    self.ctx.vault.initialize_plain()
                except Exception as exc:  # noqa: BLE001
                    QMessageBox.critical(self, "设置失败", str(exc))
                    return
                self.accept()
                return
            if len(password) < 6:
                QMessageBox.warning(self, "密码过短", "主密码至少 6 位。")
                return
            if password != self.confirm.text():
                QMessageBox.warning(self, "不一致", "两次输入的主密码不一致。")
                return
            if self._check and not self._check.isChecked():
                QMessageBox.warning(self, "请先确认", "请勾选已知晓无法恢复的风险提示。")
                return
            try:
                self.ctx.vault.initialize(password)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.critical(self, "创建失败", str(exc))
                return
        else:
            if getattr(self, "to_plain", None) is not None and self.to_plain.isChecked():
                if not password:
                    QMessageBox.warning(self, "需要主密码", "切换为免密模式需要输入一次当前主密码。")
                    return
                if not self.ctx.vault.enable_plain(password):
                    QMessageBox.warning(self, "无法切换", "主密码错误。")
                    return
                self.accept()
                return
            if not self.ctx.vault.unlock(password):
                QMessageBox.warning(self, "无法解锁", "主密码错误。")
                return
        self.accept()


class DeviceRelocateDialog(QDialog):
    """同步设备共享 + 逐本归位：新文件批量选，已入库文件逐本选。"""

    OPTIONS = [
        ("设备共享（不移动）", "设备共享"),
        ("已完结", "已完结"),
        ("未完结", "未完结"),
        ("完结未知", "完结未知"),
    ]
    NEW_OPTIONS = [
        ("按完结状态自动归位", "auto"),
        ("全部归入 已完结", "已完结"),
        ("全部归入 未完结", "未完结"),
        ("全部归入 完结未知", "完结未知"),
        ("全部留在 设备共享", "设备共享"),
    ]

    def __init__(
        self,
        items: list[dict],
        new_files: list[dict] | None = None,
        parent=None,
        hidden_kept_count: int = 0,
    ):
        super().__init__(parent)
        self.items = items
        self.new_files = new_files or []
        self.hidden_kept_count = max(0, int(hidden_kept_count))
        self._show_all_requested = False
        self.setWindowTitle("同步 / 归位设备共享")
        self.setMinimumSize(880, 580 if items else 340)
        layout = QVBoxLayout(self)
        tip_text = (
            f"已入库、但仍停在「小说书库/设备共享」的文件：{len(items)} 个。\n"
            "给每一本选择归位目录；选「设备共享（不移动）」就保持原样。"
        )
        if self.new_files:
            tip_text = (
                f"云端新文件：{len(self.new_files)} 个；已入库但仍在设备共享：{len(items)} 个。\n"
                "新文件用上面的批量选项；已入库文件逐本选择。"
            )
        tip = QLabel(
            tip_text
            + "\n确定后会在后台移动云端文件，并同步更新书库路径和完结状态。"
            + "\n同一本书库里已有完全相同的一份时，不会重新下载，直接挪到「设备共享/_已判重」留档。"
        )
        tip.setWordWrap(True)
        tip.setObjectName("hint")
        layout.addWidget(tip)
        if self.hidden_kept_count:
            hidden_tip = QLabel(
                f"另有 {self.hidden_kept_count} 本已归类/已确认保留在设备共享的书，默认不显示；"
                "需要重新整理时点下方「全部重新归类」。"
            )
            hidden_tip.setWordWrap(True)
            hidden_tip.setObjectName("hint")
            layout.addWidget(hidden_tip)

        if self.new_files:
            new_box = QGroupBox(f"云端新文件（{len(self.new_files)}）")
            new_layout = QVBoxLayout(new_box)
            names = "、".join(str(b.get("name") or "") for b in self.new_files[:6])
            more = f"…等 {len(self.new_files)} 个" if len(self.new_files) > 6 else ""
            names_label = QLabel(f"{names}{more}")
            names_label.setWordWrap(True)
            new_layout.addWidget(names_label)
            row = QHBoxLayout()
            row.addWidget(QLabel("这批新文件归位到"))
            self.new_category = QComboBox()
            for text, value in self.NEW_OPTIONS:
                self.new_category.addItem(text, value)
            row.addWidget(self.new_category, 1)
            new_layout.addLayout(row)
            layout.addWidget(new_box)
        else:
            self.new_category = None

        self.table = QTableWidget(len(items), 3)
        self.table.setHorizontalHeaderLabels(["书名", "云端文件名", "归位到"])
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.Fixed)
        self.table.setColumnWidth(2, 190)
        self._combos: list[QComboBox] = []
        for row, item in enumerate(items):
            title_item = QTableWidgetItem(str(item.get("title") or "（无书名）"))
            title_item.setToolTip(str(item.get("path") or ""))
            self.table.setItem(row, 0, title_item)
            name_item = QTableWidgetItem(Path(str(item.get("path") or "")).name)
            name_item.setToolTip(str(item.get("path") or ""))
            self.table.setItem(row, 1, name_item)
            combo = QComboBox()
            for text, value in self.OPTIONS:
                combo.addItem(text, value)
            completion = str(item.get("completion") or "")
            default = "已完结" if completion == "已完结" else "未完结" if completion == "未完结" else "完结未知"
            idx = combo.findData(default)
            combo.setCurrentIndex(max(0, idx))
            self.table.setCellWidget(row, 2, combo)
            self._combos.append(combo)
        layout.addWidget(self.table, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("开始同步 / 归位")
        if self.hidden_kept_count:
            reclassify = buttons.addButton("全部重新归类", QDialogButtonBox.ActionRole)
            reclassify.clicked.connect(self._request_show_all)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _request_show_all(self) -> None:
        self._show_all_requested = True
        self.accept()

    def show_all_requested(self) -> bool:
        return self._show_all_requested

    def new_category_value(self) -> str:
        return str(self.new_category.currentData() or "auto") if self.new_category is not None else "auto"

    def choices(self) -> list[dict]:
        out = []
        for item, combo in zip(self.items, self._combos):
            out.append({
                "path": str(item.get("path") or ""),
                "title": str(item.get("title") or ""),
                "book_id": str(item.get("book_id") or ""),
                "completion": str(item.get("completion") or ""),
                "category": str(combo.currentData() or "设备共享"),
            })
        return out


class BookDetailDialog(QDialog):
    def __init__(self, detail: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"书籍详情 - {detail.get('title', '')}")
        self.resize(760, 560)
        layout = QVBoxLayout(self)

        info = QLabel(
            f"书名：{detail.get('title', '')}    作者：{detail.get('author', '') or '（未知）'}\n"
            f"完结状态：{detail.get('completion', '')}    入库时间：{detail.get('created_at', '')}\n"
            f"标签：{'、'.join(detail.get('tags') or []) or '—'}\n"
            f"待确认：{'是 - ' + (detail.get('confirm_reason') or '') if detail.get('needs_confirm') else '否'}"
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        summary = (detail.get("summary") or "").strip()
        if summary:
            summary_box = QPlainTextEdit(summary)
            summary_box.setReadOnly(True)
            summary_box.setFixedHeight(72)
            layout.addWidget(summary_box)

        tabs = QTabWidget()
        for content in detail.get("contents", []):
            label = "正文" if content["kind"] == "main" else "番外"
            widget = QWidget()
            box = QVBoxLayout(widget)
            text = QPlainTextEdit()
            text.setReadOnly(True)
            lines = []
            for f in content["files"]:
                lines.append(
                    f"[{'当前版本' if f['is_current'] else '候选版本'}] {f['format'].upper()}  "
                    f"{f['current_name']}\n"
                    f"    字数 {f['chars']} / 章节 {f['chapter_count']} / 首章 {f['first_chapter']}\n"
                    f"    末章 {f['last_chapter']} / 解析 {f['parse_state']} {f['parse_note']}\n"
                    f"    原始名 {f['original_name']}\n"
                    f"    位置 " + "；".join(
                        f"{loc['kind']}:{loc['path']}({loc['state']})"
                        + (f"#{loc.get('note')}" if loc.get("note") else "")
                        for loc in f.get("locations", [])
                    )
                    + "\n"
                    + (f"    比较：{f['compare_note']}\n" if f.get("compare_note") else "")
                )
            text.setPlainText("\n".join(lines) or "（无文件）")
            box.addWidget(text)
            tabs.addTab(widget, f"{label}（{len(content['files'])} 个文件）")
        layout.addWidget(tabs)

        if detail.get("candidates"):
            cand_text = QPlainTextEdit()
            cand_text.setReadOnly(True)
            cand_text.setPlainText("\n".join(
                f"[{c['field']}] {c['value']}  ← {c['source_kind']}（可信度 {c['confidence']:.2f}）"
                for c in detail["candidates"]
            ))
            tabs.addTab(cand_text, "识别候选")

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)


class ConfirmBookDialog(QDialog):
    """待确认书籍的人工修正：先看原文档，再改书名/作者。"""

    def __init__(self, detail: dict, ctx=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("确认书籍信息（含原文档预览）")
        self.detail = detail
        self.ctx = ctx
        self.files = readable_files(detail)
        self._current: dict | None = None
        self._kept = ""
        self._dropped_ids: set[str] = set()
        self._sample = ""
        if self.files:
            self._sample = Path(self.files[0]["original_name"] or self.files[0]["path"]).stem
        self._fit_size()

        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        layout.setContentsMargins(10, 10, 10, 10)

        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setSpacing(8)
        body_layout.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)

        reason = QLabel(f"需要确认的原因：{detail.get('confirm_reason') or '识别不确定'}")
        reason.setWordWrap(True)
        reason.setObjectName("hint")
        body_layout.addWidget(reason)

        # 原文件名 ↔ 提取结果 对照（有多个版本时都列出来，不只看当前版）
        originals = [
            f["original_name"] or f["current_name"]
            for content in (detail.get("contents") or [])
            for f in (content.get("files") or [])
        ]
        original_text = "、".join(originals[:3]) + ("…" if len(originals) > 3 else "")
        completion_source = next(
            (c["source_kind"] for c in (detail.get("candidates") or []) if c.get("field") == "completion"),
            "",
        )
        compare = QFormLayout()
        self.original_label = QLabel(original_text or "（没有本地文件记录）")
        self.original_label.setWordWrap(True)
        self.original_label.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.original_label.setCursor(Qt.IBeamCursor)
        self.original_label.setToolTip("可以拖动选中，Ctrl+C 复制；作者名也能从这里选出来")
        original_row = QHBoxLayout()
        original_row.setContentsMargins(0, 0, 0, 0)
        original_row.setSpacing(6)
        original_row.addWidget(self.original_label, 1)
        copy_original = QPushButton("复制原名")
        copy_original.setToolTip("复制当前这一版的原文件名，方便从里面挑作者")
        copy_original.clicked.connect(self._copy_original_name)
        self.copy_original_btn = copy_original
        original_row.addWidget(copy_original)
        compare.addRow("原文件名", original_row)
        title_label = QLabel(f"{detail.get('title') or '（空）'}　←　{detail.get('title_source') or '未标注来源'}")
        title_label.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        title_label.setCursor(Qt.IBeamCursor)
        compare.addRow("提取书名", title_label)
        author_label = QLabel(
            f"{detail.get('author') or '（空）'}　←　{detail.get('author_source') or '未标注来源'}"
        )
        author_label.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        author_label.setCursor(Qt.IBeamCursor)
        compare.addRow("提取作者", author_label)
        completion_label = QLabel(f"{detail.get('completion') or '未知'}　←　{completion_source or '没有线索'}")
        completion_label.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        completion_label.setCursor(Qt.IBeamCursor)
        compare.addRow("提取完结", completion_label)
        other = [
            f"{c['value']}（{c['source_kind']}）"
            for c in (detail.get("candidates") or [])
            if c.get("field") in ("title", "author") and c.get("value") not in (detail.get("title"), detail.get("author"))
        ]
        if other:
            hint_label = QLabel("其他候选：" + "；".join(other[:4]))
            hint_label.setObjectName("hint")
            hint_label.setWordWrap(True)
            compare.addRow("", hint_label)
        body_layout.addLayout(compare)

        picker = QHBoxLayout()
        picker.addWidget(QLabel("原文档"))
        self.file_box = QComboBox()
        if self.files:
            for item in self.files:
                self.file_box.addItem(item["label"])
        else:
            self.file_box.addItem("（本地没有可读文件，可能已被清理或只存在云端）")
            self.file_box.setEnabled(False)
        self.file_box.currentIndexChanged.connect(lambda _: self._load_preview())
        picker.addWidget(self.file_box, 1)

        self.open_file_btn = QPushButton("用默认程序打开")
        self.open_file_btn.setEnabled(bool(self.files))
        self.open_file_btn.clicked.connect(self._open_file)
        picker.addWidget(self.open_file_btn)

        self.open_dir_btn = QPushButton("打开所在目录")
        self.open_dir_btn.setEnabled(bool(self.files))
        self.open_dir_btn.clicked.connect(self._open_dir)
        picker.addWidget(self.open_dir_btn)
        body_layout.addLayout(picker)

        # 版本差异待确认：同一本书有两个以上文件时，把每版的关键信息摆在一起对比
        if len(self.files) >= 2:
            tip = QLabel(f"这本书库里有 {len(self.files)} 个可读版本 —— 下面选一行就能预览"
                         f"对应那一版的正文开头，核对完再决定留哪个：")
            tip.setObjectName("hint")
            tip.setWordWrap(True)
            body_layout.addWidget(tip)
            self.version_table = QTableWidget(len(self.files), 7)
            self.version_table.setHorizontalHeaderLabels(
                ["版本", "文件名", "大小", "字数", "章节", "更新至/末章", "差异说明"])
            self.version_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            self.version_table.setSelectionBehavior(QAbstractItemView.SelectRows)
            self.version_table.setSelectionMode(QAbstractItemView.SingleSelection)
            self.version_table.verticalHeader().setVisible(False)
            header = self.version_table.horizontalHeader()
            for col in (0, 2, 3, 4, 5):
                header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
            header.setSectionResizeMode(1, QHeaderView.Stretch)
            header.setSectionResizeMode(6, QHeaderView.Stretch)
            for row_index, item in enumerate(self.files):
                chars = item.get("chars") or 0
                chapters = item.get("chapter_count") or 0
                name = item.get("original_name") or Path(item.get("path", "")).name
                note = item.get("compare_note") or ""
                if not note:
                    state = (item.get("parse_state") or "").lower()
                    note = "—" if state in ("", "ok", "done", "fine") else state
                cells = [
                    "当前版" if item.get("is_current") else "另一版",
                    name if len(name) <= 40 else name[:38] + "…",
                    human_size(item.get("size") or 0) if item.get("size") else "—",
                    f"{chars / 10000:.1f} 万字" if chars else "—",
                    f"{chapters} 章" if chapters else "—",
                    (item.get("last_chapter") or "—")[:18],
                    note,
                ]
                for col, text in enumerate(cells):
                    cell = QTableWidgetItem(str(text))
                    cell.setToolTip(name if col == 1 else str(text))
                    self.version_table.setItem(row_index, col, cell)
            self.version_table.setWordWrap(False)
            self.version_table.setFixedHeight(min(260, 34 * len(self.files) + 44))
            self.version_table.itemSelectionChanged.connect(self._sync_preview_from_table)
            body_layout.addWidget(self.version_table)
            self.version_table.selectRow(0)

            keep_row = QHBoxLayout()
            drop_n = len(self.files) - 1
            self.version_keep_btn = QPushButton(
                f"保留选中的这版（其他 {drop_n} 版移入回收站，可恢复）"
            )
            self.version_keep_btn.setToolTip("设成当前版本后，确认书籍时按这版重命名；其他版本不删，挪进回收站")
            self.version_keep_btn.setEnabled(len(self.files) >= 2 and ctx is not None)
            self.version_keep_btn.clicked.connect(self._keep_selected_version)
            keep_row.addWidget(self.version_keep_btn)

            self.version_split_btn = QPushButton("这两本不是同一本，拆成两本共存")
            self.version_split_btn.setToolTip(
                "把选中的这一版从当前书里拆出去，建成一本独立的书；原书保留自己的当前版。"
                "适合书名撞名、内容其实是两本书的情况。"
            )
            self.version_split_btn.setEnabled(len(self.files) >= 2 and ctx is not None)
            self.version_split_btn.clicked.connect(self._split_selected_version)
            keep_row.addWidget(self.version_split_btn)

            keep_row.addStretch(1)
            body_layout.addLayout(keep_row)

        self.meta_label = QLabel("")
        self.meta_label.setObjectName("hint")
        self.meta_label.setWordWrap(True)
        self.meta_label.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.meta_label.setCursor(Qt.IBeamCursor)
        self.meta_label.setToolTip("可以拖动选中，Ctrl+C 复制原文件名/首末章等线索")
        body_layout.addWidget(self.meta_label)

        encoding_row = QHBoxLayout()
        encoding_row.setContentsMargins(0, 0, 0, 0)
        encoding_row.setSpacing(6)
        encoding_row.addWidget(QLabel("预览编码"))
        self.encoding_box = QComboBox()
        self.encoding_box.setFixedWidth(150)
        self.encoding_box.setToolTip("预览乱码时手动选编码；只影响预览，不改原文件")
        for label, value in PREVIEW_ENCODINGS:
            self.encoding_box.addItem(label, value)
        self.encoding_box.setEnabled(bool(self.files))
        self.encoding_box.currentIndexChanged.connect(lambda _: self._load_preview())
        encoding_row.addWidget(self.encoding_box)
        encoding_tip = QLabel("自动识别不对时，换一个编码看正文；选对后再确认")
        encoding_tip.setObjectName("hint")
        encoding_row.addWidget(encoding_tip, 1)
        body_layout.addLayout(encoding_row)

        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setMinimumHeight(120)
        self.preview.setPlaceholderText("这里显示原文件开头，用来看清这本书到底是什么")
        body_layout.addWidget(self.preview)

        form = QFormLayout()
        self.title = QLineEdit(detail.get("title", ""))
        self.title.setFixedHeight(30)
        form.addRow("书名", self.title)
        self.author = QLineEdit(detail.get("author", ""))
        self.author.setFixedHeight(30)
        form.addRow("作者", self.author)
        completion_row = QHBoxLayout()
        completion_row.setSpacing(8)
        self.completion = QComboBox()
        self.completion.setFixedHeight(30)
        self.completion.setFixedWidth(120)
        self.completion.addItems(["已完结", "未完结", "未知"])
        self._completion_baseline = detail.get("completion") or "未知"
        self.completion.setCurrentText(self._completion_baseline)
        self.completion.currentTextChanged.connect(self._on_completion_changed)
        completion_row.addWidget(self.completion)
        self.completion_hint = QLabel("")
        self.completion_hint.setObjectName("hint")
        self.completion_hint.setWordWrap(True)
        completion_row.addWidget(self.completion_hint, 1)
        form.addRow("完结状态", completion_row)
        self._on_completion_changed(self.completion.currentText())
        body_layout.addLayout(form)

        # 提取规则：现场加一条正则，测试后可直接保存并填回
        rule_row = QHBoxLayout()
        rule_row.addWidget(QLabel("提取规则"))
        self.rule_field = QComboBox()
        self.rule_field.addItems(["书名", "作者", "完结状态"])
        self.rule_field.setFixedHeight(28)
        rule_row.addWidget(self.rule_field)
        self.rule_pattern = QLineEdit()
        self.rule_pattern.setPlaceholderText(r"正则，如 【[^】]{0,20}】 或 ^([^-]+) -")
        self.rule_pattern.setFixedHeight(28)
        rule_row.addWidget(self.rule_pattern, 2)
        self.rule_replace = QLineEdit()
        self.rule_replace.setPlaceholderText(r"替换为，如 空 或 \1")
        self.rule_replace.setFixedHeight(28)
        rule_row.addWidget(self.rule_replace, 1)
        self.rule_test_btn = QPushButton("测试并填回")
        self.rule_test_btn.clicked.connect(self._apply_rule)
        rule_row.addWidget(self.rule_test_btn)
        self.rule_save_btn = QPushButton("保存到规则库")
        self.rule_save_btn.setEnabled(ctx is not None)
        self.rule_save_btn.clicked.connect(self._save_rule)
        rule_row.addWidget(self.rule_save_btn)
        body_layout.addLayout(rule_row)

        self.rule_hint = QLabel("规则先在这本书上试，满意了再保存；保存后对以后所有导入生效。")
        self.rule_hint.setObjectName("hint")
        self.rule_hint.setWordWrap(True)
        body_layout.addWidget(self.rule_hint)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("确认并重命名")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if self.files:
            self._load_preview()
        else:
            self.meta_label.setText("没有找到可读的本地文件：可能已被清理或只存在云端。")
            self.preview.setPlainText(
                "（无法预览）这本书的本地文件已经不在。\n"
                "可以先到「任务中心」查看对应任务，或在书库确认它是否只是云端副本。"
            )

    def _on_completion_changed(self, value: str) -> None:
        """提醒「这一项被改动过」，避免改作者时顺手把完结状态带跑。"""
        source = next(
            (c.get("source_kind") for c in (self.detail.get("candidates") or []) if c.get("field") == "completion"),
            "",
        )
        base = self._completion_baseline or "未知"
        if value == base:
            if base == "未知":
                self.completion_hint.setText("识别结论：未知（文件名和正文都没给线索，可自己判断）")
            else:
                self.completion_hint.setText(f"识别为「{base}」" + (f"，依据 {source}" if source else ""))
        else:
            self.completion_hint.setText(
                f"你把它从「{base}」改成了「{value}」——确认前再核对一下，入库后按这个状态归类"
            )

    def _fit_size(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            self.resize(900, 700)
            return
        avail = screen.availableGeometry()
        self.resize(
            min(900, max(700, avail.width() - 60)),
            min(700, max(520, avail.height() - 60)),
        )

    def _sync_preview_from_table(self) -> None:
        """点「版本对比」里某一行，就把下面的原文档预览切到那一版。"""
        row = self.version_table.currentRow()
        if 0 <= row < len(self.files) and self.file_box.currentIndex() != row:
            self.file_box.setCurrentIndex(row)

    def _split_selected_version(self) -> None:
        """把选中的那一版拆成一本独立书，原书保留当前版。"""
        if self.ctx is None or not hasattr(self, "version_table") or len(self.files) < 2:
            return
        row = self.version_table.currentRow()
        if row < 0 or row >= len(self.files):
            return
        split = self.files[row]
        if split.get("file_id", "") in self._dropped_ids:
            QMessageBox.information(self, "已经拆过", "这一版已经处理过，不能再拆。")
            return
        if split.get("is_current"):
            QMessageBox.information(
                self, "不能拆当前版",
                "当前版是原书正在用的正文。请先选中「另一版」再拆；"
                "如果确实要把当前版拆走，先保留另一版，再拆这一版。",
            )
            return
        dialog = SplitBookDialog(
            self.detail.get("title", ""), self.detail.get("author", ""),
            self.completion.currentText(), self,
            versions=[f for f in self.files if f.get("file_id") not in self._dropped_ids],
            split_file_id=split.get("file_id", ""),
        )
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        # 拆哪一版以弹窗里选中的为准（可以在弹窗里改），不只是表格里选的那行。
        split = next((f for f in self.files if f.get("file_id") == values["file_id"]), split)
        try:
            result = self.ctx.library.split_version_into_book(
                self.detail.get("book_id", ""), split.get("file_id", ""),
                values["title"], values["author"], values["completion"],
                safety=self.ctx.safety, library_root=self.ctx.config.dir("library"),
                confirm_two_books=values.get("confirm_two_books", False),
                distinguish_tag=values.get("distinguish_tag", ""),
                retained_file_id=values.get("retained_file_id", ""),
                retained_author=values.get("retained_author", ""),
                archive_service=self.ctx.archive,
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "拆分失败", str(exc))
            return
        self._dropped_ids.add(split.get("file_id", ""))
        cell = self.version_table.item(row, 0)
        if cell is not None:
            cell.setText("已拆成新书")
        QMessageBox.information(
            self, "已拆成两本",
            f"已把这一版拆成新书《{result['title']}》：\n{result['path']}\n\n"
            "原书会保留自己的当前版；两本现在各自独立，可以分别上传/归档。",
        )
        self.meta_label.setText(
            f"这一版已拆成新书《{result['title']}》；点「确认并重命名」把原书按当前版落名。"
        )

    def _keep_selected_version(self) -> None:
        """把选中的那版设为当前，其余版本移入回收站（不删除，随时能恢复）。"""
        if self.ctx is None or not hasattr(self, "version_table") or len(self.files) < 2:
            return
        row = self.version_table.currentRow()
        if row < 0 or row >= len(self.files):
            return
        keep = self.files[row]
        if keep.get("file_id", "") in self._dropped_ids:
            QMessageBox.information(self, "这版已拆成新书", "这一版已经拆成独立的新书，不能再当原书的版本。")
            return
        drops = [
            item for index, item in enumerate(self.files)
            if index != row and item.get("file_id", "") not in self._dropped_ids
        ]
        errors = []
        for drop in drops:
            try:
                result = self.ctx.library.apply_serial_choice(
                    self.detail.get("book_id", ""), keep.get("file_id", ""), drop.get("file_id", ""),
                    safety=self.ctx.safety, library_root=self.ctx.config.dir("library"),
                )
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{drop.get('original_name') or drop.get('path')}：{exc}")
                continue
            if result.get("failed"):
                errors.append(f"{drop.get('original_name') or drop.get('path')}：{'；'.join(result['failed'])}")
                continue
            self._dropped_ids.add(drop.get("file_id", ""))
        for index, item in enumerate(self.files):
            item["is_current"] = index == row
        for index in range(self.version_table.rowCount()):
            cell = self.version_table.item(index, 0)
            if cell is None:
                continue
            if index == row:
                cell.setText("当前版")
            elif self.files[index].get("file_id", "") in self._dropped_ids:
                cell.setText("已移入回收站")
            else:
                cell.setText("另一版")
        if errors:
            QMessageBox.warning(
                self, "部分版本没能移入回收站",
                "已保留选中版本，但下面这些版本没处理成功：\n" + "\n".join(errors[:5])
                + "\n\n可以再点一次按钮重试没成功的版本。",
            )
            self.meta_label.setText(
                f"已保留「{keep.get('original_name') or keep.get('path')}」为当前版本；"
                f"已处理 {len(self._dropped_ids)} 版，仍有 {len(errors)} 版未移入回收站。"
            )
            return
        self.version_keep_btn.setEnabled(False)
        self.meta_label.setText(
            f"已保留「{keep.get('original_name') or keep.get('path')}」为当前版本，"
            f"另外 {len(self._dropped_ids)} 版已移入回收站（可恢复）；点「确认并重命名」按这版落名。"
        )
        # 合作模式下的提示性返回，不改变对话框结果
        self._kept = keep.get("file_id", "")

    def _load_preview(self) -> None:
        index = self.file_box.currentIndex()
        if index < 0 or index >= len(self.files):
            return
        item = self.files[index]
        self._current = item
        fmt = (item.get("format") or "").lower()
        self.encoding_box.setEnabled(fmt == "txt")
        encoding = str(self.encoding_box.currentData() or "") if fmt == "txt" else ""
        result = read_head(
            item["path"], item["format"], archive_inner=item.get("archive_inner", ""),
            encoding=encoding,
        )

        meta = []
        if item["size"]:
            meta.append(f"{item['size'] / 1024 / 1024:.2f} MB" if item["size"] > 1024 * 1024
                        else f"{max(1, item['size'] // 1024)} KB")
        if item["chars"]:
            meta.append(f"{item['chars']} 字")
        if item["chapter_count"]:
            meta.append(f"{item['chapter_count']} 章")
        if item["first_chapter"]:
            meta.append(f"首章「{item['first_chapter']}」")
        if item["last_chapter"]:
            meta.append(f"末章「{item['last_chapter']}」")
        if item["original_name"]:
            meta.append(f"原始名 {item['original_name']}")
        meta.append(f"路径 {item['path']}")
        note = result.get("note") or ""
        self.meta_label.setText(" ｜ ".join(meta) + (f"\n{note}" if note else ""))

        if result.get("ok"):
            self.preview.setPlainText(result.get("text") or "")
        else:
            self.preview.setPlainText(f"（无法预览）{note}")

    def _test_rule(self) -> tuple[bool, str, str]:
        pattern = self.rule_pattern.text().strip()
        ok, message = check_pattern(pattern)
        if not ok:
            return False, message, ""
        sample = self._sample or ""
        try:
            result = re.sub(pattern, self.rule_replace.text(), sample)
        except re.error as exc:
            return False, f"替换模板有误：{exc}", ""
        return True, f"{sample} → {result or '（空）'}", result

    def _apply_rule(self) -> None:
        ok, message, result = self._test_rule()
        if not ok:
            self.rule_hint.setText(message)
            return
        field = self.rule_field.currentText()
        cleaned = (result or "").strip(" -_—–·.,，。")
        if field == "书名":
            if cleaned:
                self.title.setText(cleaned[:120])
        elif field == "作者":
            self.author.setText(cleaned[:40])
        else:
            if STATUS_ONGOING_RE.search(result or ""):
                self.completion.setCurrentText("未完结")
            elif STATUS_COMPLETE_RE.search(result or ""):
                self.completion.setCurrentText("已完结")
            else:
                self.completion.setCurrentText("未知")
        self.rule_hint.setText(f"{message}　→　已填入「{field}」，可以接着手改")

    def _save_rule(self) -> None:
        if self.ctx is None:
            self.rule_hint.setText("当前没有规则库，无法保存；可以先「测试并填回」再手工确认。")
            return
        ok, message, _ = self._test_rule()
        if not ok:
            self.rule_hint.setText(message)
            return
        pattern = self.rule_pattern.text().strip()
        replacement = self.rule_replace.text()
        rule = {
            "id": "r_user_" + hashlib.md5((pattern + "\x00" + replacement).encode("utf-8")).hexdigest()[:10],
            "name": f"人工规则·{self.rule_field.currentText()}",
            "target": "filename",
            "pattern": pattern,
            "replacement": replacement,
            "priority": 15,
            "enabled": True,
        }
        saved, msg = self.ctx.rules.upsert_rule(rule)
        if saved:
            self.rule_hint.setText(f"{msg}。以后导入的文件会先用这条规则清洗文件名再识别。")
        else:
            self.rule_hint.setText(msg)

    def _copy_original_name(self) -> None:
        """复制当前这一版的原文件名，方便直接粘贴后从里面挑作者。"""
        item = self._current or (self.files[0] if self.files else None)
        name = ""
        if item:
            name = item.get("original_name") or item.get("current_name") or Path(item.get("path", "")).name
        if not name:
            name = self.original_label.text()
        QApplication.clipboard().setText(name)

    def _open_file(self) -> None:
        if not self._current:
            return
        try:
            path = self._current["path"]
            inner = self._current.get("archive_inner") or ""
            if inner and self.ctx is not None:
                cache = Path(self.ctx.config.dir("temp")) / "归档阅读缓存"
                path = str(self.ctx.archive.materialize(Path(path), inner, cache))
            os.startfile(path)  # noqa: S606
        except OSError as exc:
            QMessageBox.warning(self, "打开失败", f"系统无法打开该文件：{exc}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "打开失败", f"归档条目临时解压失败：{exc}")

    def _open_dir(self) -> None:
        if not self._current:
            return
        try:
            os.startfile(str(Path(self._current["path"]).parent))  # noqa: S606
        except OSError as exc:
            QMessageBox.warning(self, "打开失败", f"系统无法打开目录：{exc}")

    def values(self) -> dict:
        return {
            "title": self.title.text().strip(),
            "author": self.author.text().strip(),
            "completion": self.completion.currentText(),
        }


class ArchivePasswordDialog(QDialog):
    def __init__(self, message: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("输入压缩包密码")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        label = QLabel(message)
        label.setWordWrap(True)
        layout.addWidget(label)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText("输入密码后可继续任务")
        layout.addWidget(self.password)
        self.save = QCheckBox("解压成功后保存到密码库")
        self.save.setChecked(True)
        layout.addWidget(self.save)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class PasswordEntryDialog(QDialog):
    def __init__(self, entry: dict | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("密码条目")
        self.setMinimumWidth(430)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.password = QLineEdit((entry or {}).get("password", ""))
        self.password.setEchoMode(QLineEdit.Password)
        form.addRow("密码", self.password)
        self.note = QLineEdit((entry or {}).get("note", ""))
        form.addRow("备注", self.note)
        self.source = QLineEdit((entry or {}).get("source", ""))
        form.addRow("来源", self.source)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> dict:
        return {
            "password": self.password.text(),
            "note": self.note.text().strip(),
            "source": self.source.text().strip(),
        }


class DeleteBookDialog(QDialog):
    """删除一本书：先把本地文件挪进待删除区（不直接删），云端默认不动。"""

    def __init__(self, detail: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("删除书籍")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)

        local: list[str] = []
        cloud: list[str] = []
        for content in detail.get("contents") or []:
            for file_row in content.get("files") or []:
                for loc in file_row.get("locations") or []:
                    if loc.get("kind") == "local":
                        local.append(loc.get("path", ""))
                    elif loc.get("kind") == "cloud":
                        cloud.append(loc.get("path", ""))
        self.local_paths = [p for p in local if p]
        self.cloud_paths = [p for p in cloud if p]

        title = QLabel(f"《{detail.get('title') or '未命名'}》　作者：{detail.get('author') or '（未知）'}")
        title.setObjectName("title")
        layout.addWidget(title)

        info = QLabel(
            f"本地文件 {len(self.local_paths)} 个　｜　云端已上传记录 {len(self.cloud_paths)} 个\n"
            "删除后这本书的书名/作者/候选/文件与上传记录会从数据库里消失，无法恢复。"
        )
        info.setWordWrap(True)
        info.setObjectName("hint")
        layout.addWidget(info)

        files_view = QPlainTextEdit()
        files_view.setReadOnly(True)
        files_view.setFixedHeight(120)
        files_view.setPlainText(
            "本地：\n" + ("\n".join(self.local_paths) if self.local_paths else "（没有本地副本）")
            + "\n\n云端：\n" + ("\n".join(self.cloud_paths) if self.cloud_paths else "（云端没有记录）")
        )
        layout.addWidget(files_view)

        self.keep_local = QCheckBox("本地文件移入待删除区（还要在「待删除区」再确认一次才会真的删掉）")
        self.keep_local.setChecked(bool(self.local_paths))
        self.keep_local.setEnabled(bool(self.local_paths))
        layout.addWidget(self.keep_local)

        self.drop_cloud = QCheckBox("同时删除云盘上的同名副本（不可恢复，网盘里就真没了）")
        self.drop_cloud.setChecked(False)
        self.drop_cloud.setEnabled(bool(self.cloud_paths))
        layout.addWidget(self.drop_cloud)

        warn = QLabel(
            "不收进待删除区 = 本地文件留在原地但数据库不再管它，之后清理/上传都找不到这本书。"
        )
        warn.setObjectName("hint")
        warn.setWordWrap(True)
        layout.addWidget(warn)

        buttons = QDialogButtonBox()
        ok = buttons.addButton("删除这本书", QDialogButtonBox.DestructiveRole)
        cancel = buttons.addButton("取消", QDialogButtonBox.RejectRole)
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        layout.addWidget(buttons)

    def options(self) -> dict:
        return {
            "remove_local": self.keep_local.isChecked(),
            "remove_cloud": self.drop_cloud.isChecked(),
        }


def ask_text(parent, title: str, label: str, default: str = "") -> str | None:
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setMinimumWidth(420)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(label))
    edit = QLineEdit(default)
    layout.addWidget(edit)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec() == QDialog.Accepted:
        return edit.text()
    return None


def ask_multiline(parent, title: str, label: str, placeholder: str = "", rows: int = 10) -> str | None:
    """多行输入（批量粘贴密码、批量候选用）。"""
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setMinimumWidth(560)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(label))
    edit = QPlainTextEdit()
    edit.setPlaceholderText(placeholder)
    edit.setMinimumHeight(rows * 22)
    layout.addWidget(edit, 1)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec() == QDialog.Accepted:
        return edit.toPlainText()
    return None


class NameRuleDialog(QDialog):
    """给一个压缩包 / 一批待确认书指定「只这一次用」的文件名正则。

    两种模式：
    - 清洗：先用正则替换文件名，再交给原来的识别逻辑；
    - 直接解析：正则里写 (?P<title>...)、(?P<author>...) 等命名分组，直接取字段。
    """

    def __init__(self, ctx, samples: list[str], heading: str = "本包文件名正则",
                 scope_note: str = "", accept_text: str = "用这条规则",
                 show_force: bool = False, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.samples = [s for s in samples if s]
        self.setWindowTitle(heading)
        self.setMinimumWidth(760)
        layout = QVBoxLayout(self)

        title = QLabel(heading)
        title.setObjectName("title")
        layout.addWidget(title)
        note = QLabel(scope_note or "这条规则只在本次操作里生效，不会写进全局规则库。")
        note.setObjectName("hint")
        note.setWordWrap(True)
        layout.addWidget(note)

        form = QFormLayout()
        self.preset = QComboBox()
        self.preset.addItem("（不用已有规则，自己填）", None)
        for rule in (ctx.rules.rules if ctx is not None and ctx.rules is not None else []):
            if rule.get("target") in ("filename", "all", None):
                self.preset.addItem(
                    f"{rule.get('name') or rule.get('id')}（{rule.get('target') or 'filename'}）",
                    rule,
                )
        self.preset.currentIndexChanged.connect(self._load_preset)
        form.addRow("从规则库载入", self.preset)

        mode_row = QHBoxLayout()
        self.clean_radio = QRadioButton("先清洗文件名，再按原逻辑识别")
        self.capture_radio = QRadioButton("直接用命名分组取书名/作者")
        self.clean_radio.setChecked(True)
        self.clean_radio.toggled.connect(self._sync_mode)
        mode_row.addWidget(self.clean_radio)
        mode_row.addWidget(self.capture_radio)
        mode_row.addStretch(1)
        form.addRow("解析方式", mode_row)

        self.pattern = QLineEdit()
        self.pattern.setPlaceholderText(r"例：^【[^】]{0,20}】 或 ^(?P<title>[^【]+)【(?P<status>[^】]+)】")
        form.addRow("正则表达式", self.pattern)
        self.replacement = QLineEdit()
        self.replacement.setPlaceholderText(r"替换为（可空，支持 \1）；直接解析模式不用填")
        form.addRow("替换为", self.replacement)

        self.sample = QComboBox()
        self.sample.setEditable(True)
        self.sample.addItems(self.samples[:20])
        if not self.samples:
            self.sample.setEditText("")
        self.sample.currentTextChanged.connect(self._preview)
        form.addRow("测试文件名", self.sample)
        layout.addLayout(form)

        hint = QLabel(
            "直接解析模式至少要有 (?P<title>...)，还可以加 (?P<author>...)、"
            "(?P<status>完结|连载中)、(?P<update_seq>\\d+)、(?P<version>标签)。"
            "正则作用于去掉扩展名的文件名；如果正则里写了 .txt，也会拿完整文件名再匹配一次。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        test_row = QHBoxLayout()
        test_btn = QPushButton("测试这条规则")
        test_btn.clicked.connect(self._preview)
        test_row.addWidget(test_btn)
        test_row.addStretch(1)
        layout.addLayout(test_row)
        self.preview_text = QPlainTextEdit()
        self.preview_text.setReadOnly(True)
        self.preview_text.setFixedHeight(90)
        self.preview_text.setPlaceholderText("填好正则后点「测试这条规则」，这里显示识别出的书名/作者/状态")
        layout.addWidget(self.preview_text)

        if show_force:
            self.force = QCheckBox("这个包之前导入过，也强制重新解压、重新识别（同名书会走查重，不会重复建记录）")
            self.force.setChecked(False)
            layout.addWidget(self.force)
        else:
            self.force = None

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(accept_text)
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._sync_mode()

    def _load_preset(self) -> None:
        rule = self.preset.currentData()
        if not isinstance(rule, dict):
            return
        self.clean_radio.setChecked(True)
        self.pattern.setText(rule.get("pattern") or "")
        self.replacement.setText(rule.get("replacement") or "")
        self._preview()

    def _sync_mode(self) -> None:
        capture = self.capture_radio.isChecked()
        self.replacement.setEnabled(not capture)
        self.replacement.setPlaceholderText(
            "直接解析模式不用填；用 (?P<title>...) 取字段" if capture
            else r"替换为（可空，支持 \1）"
        )
        self._preview()

    def values(self) -> dict:
        return normalize_name_rule({
            "mode": "capture" if self.capture_radio.isChecked() else "clean",
            "pattern": self.pattern.text().strip(),
            "replacement": "" if self.capture_radio.isChecked() else self.replacement.text(),
        })

    def force_reimport(self) -> bool:
        return bool(self.force and self.force.isChecked())

    def _preview(self) -> None:
        sample = self.sample.currentText().strip()
        rule = self.values()
        ok, message = validate_name_rule(rule)
        if not ok:
            self.preview_text.setPlainText(message)
            return
        if not sample:
            self.preview_text.setPlainText("先选/粘贴一个这个包里的文件名再测试。")
            return
        result = preview_name_rule(sample, self.ctx.rules, rule)
        if not result.get("ok"):
            self.preview_text.setPlainText(result.get("message") or "没有匹配")
            return
        self.preview_text.setPlainText(
            f"书名：{result.get('title') or '（空）'}\n"
            f"作者：{result.get('author') or '（空，允许留空）'}\n"
            f"完结：{result.get('completion') or '未知'}"
        )

    def _accept(self) -> None:
        ok, message = validate_name_rule(self.values())
        if not ok:
            QMessageBox.warning(self, "本包正则无效", message)
            return
        if not self.samples and not self.sample.currentText().strip():
            QMessageBox.warning(self, "先测试一下", "这个包没有可读的样本文件名，请先粘贴一个文件名测试。")
            return
        sample = self.sample.currentText().strip()
        if sample:
            result = preview_name_rule(sample, self.ctx.rules, self.values())
            if not result.get("ok") or not result.get("title"):
                QMessageBox.warning(
                    self, "这条规则没取到书名",
                    (result.get("message") or "没有匹配") + "\n\n先在「测试文件名」里换一个文件名确认能匹配再继续。",
                )
                return
        self.accept()


class ReidentifyDialog(QDialog):
    """按原文件名重新识别的对照表：只列会变的书，勾哪本改哪本。"""

    COL_CHECK = 0
    COL_EVIDENCE = 1
    COL_OLD_TITLE = 2
    COL_NEW_TITLE = 3
    COL_OLD_AUTHOR = 4
    COL_NEW_AUTHOR = 5
    COL_TAGS = 6

    def __init__(self, rows: list[dict], parent=None):
        super().__init__(parent)
        self.setWindowTitle("按文件名重新识别（改前对照）")
        self.resize(1180, 520)
        self.rows = rows
        layout = QVBoxLayout(self)

        hint = QLabel(
            f"共 {len(rows)} 项按登记的原文件名重跑后识别结果有变化。勾选的才改，"
            "改的是数据库里的名称 / 来源，原来的值会写进审计日志。"
            "「名称（新，可改）」「来源（新，可改）」两列可以直接双击改，改过会自动勾选。"
            "原文件名括号里的分类会同时补进分类列，已有的不动。"
            "网盘上的文件名跟着本地文件名走，所以下面「同时改本地文件名」默认勾着。"
        )
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        layout.addWidget(hint)

        self.resize(1180, min(280 + 56 * len(rows), 860))
        self.table = QTableWidget(len(rows), 7)
        self.table.setHorizontalHeaderLabels(
            ["改", "依据文件名", "名称（原）", "名称（新，可改）", "来源（原）",
             "来源（新，可改）", "新增分类"]
        )
        for col in range(7):
            item = self.table.horizontalHeaderItem(col)
            if item is not None:
                item.setTextAlignment(Qt.AlignCenter)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(
            QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
            | QAbstractItemView.AnyKeyPressed
        )
        # D 方案：固定行高、保留完整文件名，靠横竖线和斑马纹分隔，不再让长文件名把行撑到 100+
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.ElideNone)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        c = palette()
        self.table.setStyleSheet(
            f"QTableWidget::item {{ border-right: 1px solid {c['border2']}; "
            f"border-bottom: 1px solid {c['border2']}; padding: 0 8px; }}"
        )
        self.table.verticalHeader().setDefaultSectionSize(56)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(self.COL_CHECK, QHeaderView.Fixed)
        self.table.setColumnWidth(self.COL_CHECK, 38)
        header.setSectionResizeMode(self.COL_EVIDENCE, QHeaderView.Stretch)
        header.setSectionResizeMode(self.COL_OLD_TITLE, QHeaderView.Stretch)
        header.setSectionResizeMode(self.COL_NEW_TITLE, QHeaderView.Stretch)
        header.setSectionResizeMode(self.COL_OLD_AUTHOR, QHeaderView.Fixed)
        self.table.setColumnWidth(self.COL_OLD_AUTHOR, 108)
        header.setSectionResizeMode(self.COL_NEW_AUTHOR, QHeaderView.Fixed)
        self.table.setColumnWidth(self.COL_NEW_AUTHOR, 108)
        header.setSectionResizeMode(self.COL_TAGS, QHeaderView.Fixed)
        self.table.setColumnWidth(self.COL_TAGS, 132)
        header.setMinimumSectionSize(36)
        self.table.horizontalHeaderItem(self.COL_CHECK).setTextAlignment(Qt.AlignCenter)

        for index, row in enumerate(rows):
            check = QTableWidgetItem("")
            check.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            check.setCheckState(Qt.Checked if row["changed"] else Qt.Unchecked)
            self.table.setItem(index, self.COL_CHECK, check)
            old_title = row["title_old"] or "（空）"
            new_title = row["title_new"] if row["title_changed"] else row["title_old"]
            old_author = row["author_old"] or "（空）"
            new_author = row["author_new"] if row["author_changed"] else row["author_old"]
            old_title_item = QTableWidgetItem(old_title)
            old_title_item.setFlags(old_title_item.flags() & ~Qt.ItemIsEditable)
            old_title_item.setToolTip("原来的名称；要改的是右边那一列")
            new_title_item = QTableWidgetItem(new_title or "")
            new_title_item.setToolTip("双击可改；改完会自动勾选这一行")
            old_author_item = QTableWidgetItem(old_author)
            old_author_item.setFlags(old_author_item.flags() & ~Qt.ItemIsEditable)
            old_author_item.setToolTip("原来的来源；要改的是右边那一列")
            new_author_item = QTableWidgetItem(new_author or "")
            new_author_item.setToolTip("双击可改；改完会自动勾选这一行")
            tags_new = row.get("tags_new") or []
            tags_item = QTableWidgetItem("、".join(item["t"] for item in tags_new))
            tags_item.setFlags(tags_item.flags() & ~Qt.ItemIsEditable)
            tags_item.setToolTip(
                "；".join(f"{item['g']}：{item['t']}" for item in tags_new)
                or "已有分类里已经包含这些分类，不重复添加"
            )
            evidence_item = QTableWidgetItem(row["evidence"])
            evidence_item.setFlags(evidence_item.flags() & ~Qt.ItemIsEditable)
            evidence_item.setToolTip(row["evidence"])
            for item in (old_title_item, new_title_item, old_author_item,
                         new_author_item, tags_item, evidence_item):
                item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            check.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(index, self.COL_EVIDENCE, evidence_item)
            self.table.setItem(index, self.COL_OLD_TITLE, old_title_item)
            self.table.setItem(index, self.COL_NEW_TITLE, new_title_item)
            self.table.setItem(index, self.COL_OLD_AUTHOR, old_author_item)
            self.table.setItem(index, self.COL_NEW_AUTHOR, new_author_item)
            self.table.setItem(index, self.COL_TAGS, tags_item)
        self.table.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self.table, 1)

        self.rename_local = QCheckBox("同时把本地文件改成新的规范名（默认勾上）")
        self.rename_local.setChecked(True)
        self.rename_local.setToolTip(
            "网盘上传用的就是本地文件名：不勾的话库里改了书名、传到网盘仍是旧名字。"
            "云端已有的旧名副本不会自动删，重新上传会多出一份新名字的。"
        )
        layout.addWidget(self.rename_local)
        why = QLabel(
            "网盘上传用的就是本地文件名，所以这里默认勾上。云端已有的旧名副本不会自动删，"
            "重新上传会多出一份新名字的，旧名那份要你自己删。"
        )
        why.setWordWrap(True)
        why.setObjectName("hint")
        layout.addWidget(why)

        buttons = QDialogButtonBox()
        ok = buttons.addButton("应用选中的改动", QDialogButtonBox.AcceptRole)
        cancel = buttons.addButton("取消", QDialogButtonBox.RejectRole)
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        layout.addWidget(buttons)
        fit_dialog_to_screen(self)

    def showEvent(self, event) -> None:  # noqa: N802
        """固定行高，不再按内容把行撑开；完整文件名看 tooltip / 折行。"""
        super().showEvent(event)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if item.column() not in (self.COL_NEW_TITLE, self.COL_NEW_AUTHOR):
            return
        self.table.resizeRowToContents(item.row())
        check = self.table.item(item.row(), self.COL_CHECK)
        if check is not None and check.checkState() != Qt.Checked:
            check.setCheckState(Qt.Checked)

    def selected_values(self) -> list[dict]:
        values: list[dict] = []
        for index, row in enumerate(self.rows):
            check = self.table.item(index, self.COL_CHECK)
            if check is None or check.checkState() != Qt.Checked:
                continue
            title_item = self.table.item(index, self.COL_NEW_TITLE)
            author_item = self.table.item(index, self.COL_NEW_AUTHOR)
            title = (title_item.text() if title_item else "").strip() or row["title_old"]
            author = (author_item.text() if author_item else "").strip()
            values.append({"book_id": row["book_id"], "title": title, "author": author})
        return values

    def selected_ids(self) -> list[str]:
        return [value["book_id"] for value in self.selected_values()]


def _clean_regex_text(text: str) -> str:
    """去掉粘贴时混进来的零宽字符/方向标记，不然正则看着对却永远不匹配。"""
    import unicodedata

    return "".join(
        ch for ch in (text or "") if unicodedata.category(ch) != "Cf"
    ).strip()


class RegexCleanDialog(QDialog):
    """选中的书按自定义正则批量改书名/作者，先预览再应用。"""

    MAX_PREVIEW = 120

    def __init__(self, rows: list[dict], parent=None, rules=None):
        super().__init__(parent)
        self.setWindowTitle("用正则批量清理")
        self.resize(920, 620)
        self.rows = rows
        self._rules = rules
        self._use_rules = False
        layout = QVBoxLayout(self)

        hint = QLabel(
            f"已选中 {len(rows)} 本。正则按 Python re 语法匹配，替换留空就是删除匹配内容；"
            "例如正则填「推荐」、替换留空，会把书名里的「推荐」全部删掉。"
            "先用书库搜索把要处理的书筛出来，再按 Ctrl+A 全选整个筛选结果，最后点这里。"
        )
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        layout.addWidget(hint)

        form = QFormLayout()
        self.target = QComboBox()
        self.target.addItem("只改书名", "title")
        self.target.addItem("只改作者", "author")
        self.target.addItem("书名和作者都改", "both")
        self.target.currentIndexChanged.connect(self._schedule_preview)
        form.addRow("改哪里", self.target)
        self.pattern = QLineEdit()
        self.pattern.setPlaceholderText("正则，例如：推荐")
        self.pattern.textChanged.connect(self._schedule_preview)
        form.addRow("正则", self.pattern)
        self.replacement = QLineEdit()
        self.replacement.setPlaceholderText("替换成什么；留空 = 删除匹配内容")
        self.replacement.textChanged.connect(self._schedule_preview)
        form.addRow("替换为", self.replacement)
        layout.addLayout(form)

        rule_bar = QHBoxLayout()
        self.total_btn = QPushButton("按总规则清理")
        self.total_btn.setToolTip(
            "直接使用「规则与词库」里启用的文件名规则（收藏数前缀、题材方括号、站点后缀等），"
            "不用再手填正则；仍会先预览再应用。"
        )
        self.total_btn.clicked.connect(self._use_total_rules)
        self.total_btn.setEnabled(rules is not None)
        rule_bar.addWidget(self.total_btn)
        self.custom_btn = QPushButton("改用手写正则")
        self.custom_btn.setToolTip("回到自己填正则的模式；总规则仍保留在规则页，可随时启停")
        self.custom_btn.clicked.connect(self._use_custom_regex)
        rule_bar.addWidget(self.custom_btn)
        rule_bar.addStretch(1)
        layout.addLayout(rule_bar)

        self.rename_local = QCheckBox("同时按新书名/作者重命名本地文件（默认勾上）")
        self.rename_local.setChecked(True)
        self.rename_local.setToolTip(
            "网盘上传用的是本地文件名；不勾只改数据库，本地文件名仍是旧的。"
        )
        layout.addWidget(self.rename_local)

        self.status = QLabel(f"已取到 {len(rows)} 本，输入正则后在这里预览。")
        self.status.setWordWrap(True)
        self.status.setObjectName("hint")
        layout.addWidget(self.status)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["字段", "改前", "改后"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.ElideNone)
        self.table.setAlternatingRowColors(True)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        head.setSectionResizeMode(1, QHeaderView.Stretch)
        head.setSectionResizeMode(2, QHeaderView.Stretch)
        layout.addWidget(self.table, 1)

        buttons = QDialogButtonBox()
        self.ok = buttons.addButton("应用正则", QDialogButtonBox.AcceptRole)
        cancel = buttons.addButton("取消", QDialogButtonBox.RejectRole)
        self.ok.setEnabled(False)
        self.ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        layout.addWidget(buttons)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(280)
        self._timer.timeout.connect(self._preview)
        self._changes: list[dict] = []
        if rules is not None:
            # 默认就是「按总规则清理」，不再让用户先点一个专门按钮；
            # 想手写正则再点「改用手写正则」。
            self._use_total_rules()
        fit_dialog_to_screen(self)

    def _use_total_rules(self) -> None:
        """切到总规则模式：不手填正则，直接用规则页里启用的文件名规则。"""
        if self._rules is None:
            return
        if not self._rules.enabled_rules("filename"):
            self.status.setText("规则页里没有启用的文件名规则，先去「规则与词库」里启用。")
            return
        self._use_rules = True
        self.ok.setText("应用总规则")
        self.target.blockSignals(True)
        self.target.setCurrentIndex(0)           # 总规则按文件名整理，默认只改书名
        self.target.blockSignals(False)
        self.target.setEnabled(False)
        self.pattern.blockSignals(True)
        self.pattern.clear()
        self.pattern.setEnabled(False)
        self.pattern.setPlaceholderText("已切换为总规则，不需要手填正则")
        self.pattern.blockSignals(False)
        self.replacement.blockSignals(True)
        self.replacement.clear()
        self.replacement.setEnabled(False)
        self.replacement.blockSignals(False)
        self.status.setText(
            f"已切到总规则：{len(self._rules.enabled_rules('filename'))} 条启用的文件名规则，正在预览…"
        )
        self._preview()

    def _use_custom_regex(self) -> None:
        self._use_rules = False
        self.ok.setText("应用正则")
        self.target.setEnabled(True)
        self.pattern.setEnabled(True)
        self.replacement.setEnabled(True)
        self.pattern.setPlaceholderText("正则，例如：推荐")
        self.status.setText("已切回手写正则，输入后在这里预览。")
        self._preview()

    def _schedule_preview(self) -> None:
        self._timer.start()

    def _preview(self) -> None:
        if self._use_rules:
            if self._rules is None:
                self._show_changes([], "规则库不可用。")
                return
            enabled = self._rules.enabled_rules("filename")
            if not enabled:
                self._show_changes([], "规则页里没有启用的文件名规则，先去「规则与词库」里启用。")
                return
            changes: list[dict] = []
            for row in self.rows:
                old = row.get("title") or ""
                new = self._rules.apply(old, target="filename")
                new = re.sub(r"\s{2,}", " ", new).strip()
                if new and new != old:
                    changes.append({"field": "书名", "old": old, "new": new})
            empty = (
                f"总规则（启用的 {len(enabled)} 条文件名规则）没有匹配到可修改的书名"
                f"（取到 {len(self.rows)} 本）。"
            )
            self._show_changes(changes, empty)
            return

        pattern = _clean_regex_text(self.pattern.text())
        if not pattern.strip():
            self.status.setText("输入正则后在这里预览。")
            self.ok.setEnabled(False)
            self.table.setRowCount(0)
            self._changes = []
            return
        try:
            regex = re.compile(pattern)
            regex.sub(self.replacement.text(), "")
        except re.error as exc:
            self.status.setText(f"正则无效：{exc}")
            self.ok.setEnabled(False)
            self.table.setRowCount(0)
            self._changes = []
            return

        target = self.target.currentData()
        replacement = self.replacement.text()
        changes = []
        for row in self.rows:
            if target in ("title", "both"):
                old = row.get("title") or ""
                new = regex.sub(replacement, old)
                new = re.sub(r"\s{2,}", " ", new).strip()
                if new and new != old:
                    changes.append({"field": "书名", "old": old, "new": new})
            if target in ("author", "both"):
                old = row.get("author") or ""
                new = regex.sub(replacement, old)
                new = re.sub(r"\s{2,}", " ", new).strip()
                if new != old:
                    changes.append({"field": "作者", "old": old, "new": new})

        empty = ""
        if self.rows:
            sample = str(self.rows[0].get("title") or "")
            empty = (
                f"这个正则没有匹配到可修改的内容（取到 {len(self.rows)} 本，"
                f"第一本：{sample[:60]}）。"
            )
        self._show_changes(changes, empty)

    def _show_changes(self, changes: list[dict], empty_message: str = "") -> None:
        self._changes = changes
        shown = changes[: self.MAX_PREVIEW]
        self.table.setRowCount(len(shown))
        for index, change in enumerate(shown):
            for col, text in enumerate((change["field"], change["old"] or "（空）",
                                        change["new"] or "（空）")):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                self.table.setItem(index, col, item)
        self.table.resizeRowsToContents()
        if not changes:
            if not self.rows:
                self.status.setText("没有取到选中的书，请关掉窗口重新选中再点一次。")
            else:
                self.status.setText(empty_message or "没有匹配到可修改的内容。")
            self.ok.setEnabled(False)
            return
        extra = f"（只预览前 {len(shown)} 条，应用时会处理全部）" if len(changes) > len(shown) else ""
        self.status.setText(f"将修改 {len(changes)} 处{extra}。")
        self.ok.setEnabled(True)

    def values(self) -> dict:
        return {
            "pattern": _clean_regex_text(self.pattern.text()),
            "replacement": self.replacement.text(),
            "target": self.target.currentData(),
            "rename": self.rename_local.isChecked(),
            "use_rules": self._use_rules,
        }


class SameBookDialog(QDialog):
    """全库疑似同一本书的分组结果。只给线索，不替用户合并/删除。"""

    def __init__(self, groups: list[dict], parent=None):
        super().__init__(parent)
        total = sum(len(group["books"]) for group in groups)
        same_author = sum(1 for group in groups if group.get("same_author"))
        self.setWindowTitle(f"疑似同一本书 · {len(groups)} 组")
        self.resize(1180, min(260 + 42 * total, 760))
        layout = QVBoxLayout(self)

        title = QLabel(
            f"扫描到 {len(groups)} 组疑似同一本书，共 {total} 本"
            + (f"；其中同作者/作者未填 {same_author} 组，优先看这些" if same_author else "")
        )
        title.setWordWrap(True)
        title.setObjectName("title")
        layout.addWidget(title)
        hint = QLabel(
            "只是按「书名主体」分组：括号里的 (双性)、[BDSM]、【总攻】等说明会先去掉，"
            "繁體和简体也按同一个书名算（「風流美人」和「风流美人」会进同一组）。"
            "同组可能只是撞名，也可能作者不同。核对时按住 Ctrl/Shift 选中要处理的几行"
            "（通常留一本、把重复的那几本选中），点下面的「选中行放入待确认」；"
            "文件不会移动，到待确认里再改书名/作者、确认或删除。"
        )
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        layout.addWidget(hint)

        self.table = QTableWidget(total, 7)
        self.table.setHorizontalHeaderLabels(
            ["组", "书名", "作者", "完结", "字数 / 章节", "文件", "判断依据"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.ElideNone)
        self.table.setAlternatingRowColors(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Interactive)
        self.table.setColumnWidth(1, 230)
        header.setSectionResizeMode(2, QHeaderView.Interactive)
        self.table.setColumnWidth(2, 110)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.Interactive)
        self.table.setColumnWidth(4, 150)
        header.setSectionResizeMode(5, QHeaderView.Stretch)
        header.setSectionResizeMode(6, QHeaderView.Stretch)

        row_index = 0
        tint_tokens = palette()
        for group_no, group in enumerate(groups, 1):
            tint = QColor(
                tint_tokens["surface2"] if group_no % 2 == 0 else tint_tokens["surface"]
            )
            for book in group["books"]:
                values = [
                    f"第 {group_no} 组",
                    book["title"] or "（未知）",
                    book["author"] or "（未知）",
                    book["completion"] or "未知",
                    f"{(book['chars'] or 0):,} 字 / {book['chapters'] or 0} 章",
                    book["name"] or book["path"] or "（无本地文件）",
                    group["reason"],
                ]
                for col, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setBackground(tint)
                    if col == 0:
                        item.setData(Qt.UserRole, book["book_id"])
                    if col == 5:
                        item.setToolTip(book["path"] or book["name"])
                    self.table.setItem(row_index, col, item)
                row_index += 1
        self.table.resizeRowsToContents()
        layout.addWidget(self.table, 1)

        self._send_ids: list[str] = []
        self._mark_ids: list[str] = []
        self.mark_distinct = False
        buttons = QDialogButtonBox()
        send = QPushButton("选中行放入待确认")
        send.setObjectName("primary")
        send.setToolTip("把选中的书从书库退回待确认；文件不移动，到待确认里改书名/作者、确认或删除")
        send.clicked.connect(self._send_selected)
        buttons.addButton(send, QDialogButtonBox.ActionRole)
        mark = QPushButton("标记为不同书（不再扫）")
        mark.setToolTip(
            "选中的这几本确认是同名但不同的书：记下来，以后查重不再把它们凑成一组。\n"
            "书留在书库不动，也不会被退回待确认。"
        )
        mark.clicked.connect(self._mark_selected)
        buttons.addButton(mark, QDialogButtonBox.ActionRole)
        close = buttons.addButton("关闭", QDialogButtonBox.RejectRole)
        close.clicked.connect(self.reject)
        layout.addWidget(buttons)
        fit_dialog_to_screen(self)

    def selected_book_ids(self) -> list[str]:
        """当前表格选中行对应的 book_id；确认放入后返回那次选中的快照。"""
        if self._send_ids:
            return list(self._send_ids)
        ids: list[str] = []
        seen: set[str] = set()
        for index in self.table.selectionModel().selectedRows():
            item = self.table.item(index.row(), 0)
            book_id = item.data(Qt.UserRole) if item else None
            if book_id and book_id not in seen:
                seen.add(book_id)
                ids.append(book_id)
        return ids

    def marked_book_ids(self) -> list[str]:
        return list(self._mark_ids)

    def _mark_selected(self) -> None:
        """选中的书确实是「同名不同的书」：不退回待确认，只记一笔免查重。"""
        ids = self.selected_book_ids()
        if len(ids) < 2:
            QMessageBox.information(
                self, "标记为不同书",
                "至少选两本（同一组里撞名的书）才能标记为不同书。",
            )
            return
        if QMessageBox.question(
            self, "标记为不同书",
            f"把选中的 {len(ids)} 本记为「同名但是不同的书」？\n\n"
            "· 书留在书库不动，也不会退回待确认\n"
            "· 以后查重扫描会跳过这一组，不再凑到一起",
        ) != QMessageBox.Yes:
            return
        self._mark_ids = ids
        self.mark_distinct = True
        self.accept()

    def _send_selected(self) -> None:
        ids = self.selected_book_ids()
        if not ids:
            QMessageBox.information(
                self, "还没选书",
                "先在表格里点一行；要选同一组里的多本，按住 Ctrl 或 Shift 再点。",
            )
            return
        if QMessageBox.question(
            self, "放入待确认",
            f"把选中的 {len(ids)} 本从书库退回待确认？\n\n"
            "· 文件不移动，仍在原来的书库目录\n"
            "· 它们会从书库列表消失，出现在「待确认中心」的「疑似重复」分类里\n"
            "· 在待确认里可以改书名/作者、确认入库，或者把多余的移入回收站",
        ) != QMessageBox.Yes:
            return
        self._send_ids = ids
        self.accept()


def fit_dialog_to_screen(dialog, min_width: int = 720, min_height: int = 380,
                         bottom_margin: int = 120) -> None:
    """把弹窗拉回屏幕可用区域内：内容再多也靠内部滚动，别把底部按钮顶到屏幕外。"""
    screen = None
    parent = dialog.parent()
    if parent is not None and hasattr(parent, "screen"):
        screen = parent.screen()
    if screen is None:
        screen = QApplication.primaryScreen()
    if screen is None:
        return
    avail = screen.availableGeometry()
    width = min(dialog.width(), max(min_width, avail.width() - 60))
    height = min(dialog.height(), max(min_height, avail.height() - bottom_margin))
    dialog.resize(width, height)
    dialog.move(avail.left() + max(0, (avail.width() - width) // 2),
                avail.top() + max(0, (avail.height() - height) // 2))


class ImportConfirmDialog(QDialog):
    """一个任务导完后的交代：入库多少、待确认多少（各自带原因）、哪些文件没进来。"""

    def __init__(self, books: list[dict], source_note: str = "", parent=None,
                 extras: dict | None = None, heading: str = "", readonly: bool = False):
        super().__init__(parent)
        self.setWindowTitle(heading or "导入完成 · 这批书的去处")
        self.readonly = readonly
        self.good = [b for b in books if b.get("ok")]
        self.bad = [b for b in books if not b.get("ok")]
        self.extras = extras or {}
        self._loose = self._collect_loose()

        def table_h(count: int) -> int:
            # 表头 42 + 每行 52：书名/原文件名一长就折成两行，按 40 算会把第二行切掉
            return 42 + 52 * min(count, 8)

        def bad_h(count: int) -> int:
            # 待确认那表多一列原因，两行起步还常折三行，按 200 打底免得内容被切掉
            return max(200, 42 + 66 * min(count, 8))

        need = 150
        if self.good:
            need += 34 + table_h(len(self.good)) + 16
        if self.bad:
            need += 34 + bad_h(len(self.bad)) + 16
        if self._loose:
            need += 110
        self.resize(1080, min(need + 260, 760))

        layout = QVBoxLayout(self)
        single_pkg = "压缩包" in (source_note or "")
        title = QLabel(heading or (f"{'这个压缩包' if single_pkg else '这一批'}导入完成"))
        title.setObjectName("title")
        layout.addWidget(title)
        if source_note:
            note = QLabel(source_note)
            note.setObjectName("hint")
            note.setWordWrap(True)
            layout.addWidget(note)

        # 一句话总览：入库几本、待定几本、没进来几个
        counts = summarize([b.get("reason", "") for b in self.bad])
        bits = [f"直接入库 {len(self.good)} 本", f"待确认 {len(self.bad)} 本"]
        cat_text = "、".join(f"{name} {counts[name]}" for name in ORDER if counts.get(name))
        if cat_text:
            bits[1] += f"（{cat_text}）"
        if self._loose:
            bits.append(f"没进书库 {len(self._loose)} 个")
        summary = QLabel("· ".join(bits))
        summary.setWordWrap(True)
        summary.setObjectName("hint")
        layout.addWidget(summary)

        # 三块清单改成三个标签页：纵向堆叠时书一多就把窗口顶到屏幕外、底部按钮点不到，
        # 分页之后窗口高度固定，一页看一类，按钮永远留在下面。
        tabs = QTabWidget()
        tabs.setDocumentMode(True)
        layout.addWidget(tabs, 1)

        if self.good:
            self.good_table = QTableWidget(len(self.good), 4)
            self.good_table.setHorizontalHeaderLabels(
                ["新名字（可改）", "作者（可改）", "完结", "原始文件名（比对用）"])
            self._style_table(self.good_table, [0, 3], {2: 96})
            for index, row in enumerate(self.good):
                self._fill_row(self.good_table, index, row)
            page = QWidget()
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 0, 0, 0)
            page_layout.addWidget(self.good_table)
            self._add_scroll_tab(tabs, page, f"直接入库（{len(self.good)} 本）")

        if self.bad:
            self.bad_table = QTableWidget(len(self.bad), 6)
            self.bad_table.setHorizontalHeaderLabels(
                ["选", "新名字（可改）", "作者（可改）", "完结", "原始文件名（比对用）", "待确认原因"])
            self._style_table(self.bad_table, [1, 4], {0: 44, 3: 96, 5: 260})
            for index, row in enumerate(self.bad):
                mark = QTableWidgetItem("")
                mark.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                mark.setCheckState(Qt.Unchecked)   # 默认留在待确认页
                self.bad_table.setItem(index, 0, mark)
                self._fill_row(self.bad_table, index, row, offset=1)
                reason_text = row.get("reason") or "需要确认"
                tag = short_note(reason_text, limit=1)
                # 原因原文里本来就带着类别名（「版本差异待确认：…」），别再前缀一遍
                why_text = reason_text if tag in reason_text else f"{short_note(reason_text)}：{reason_text}"
                why = QTableWidgetItem(why_text)
                why.setFlags(Qt.ItemIsEnabled)
                why.setToolTip(reason_text)
                self.bad_table.setItem(index, 5, why)
            page = QWidget()
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 0, 0, 0)
            page_layout.addWidget(self.bad_table)
            self._add_scroll_tab(tabs, page, f"待确认（{len(self.bad)} 本）")

        if self._loose:
            text = QLabel("\n".join(self._loose[:80]) + ("\n…" if len(self._loose) > 80 else ""))
            text.setWordWrap(True)
            text.setTextInteractionFlags(Qt.TextSelectableByMouse)
            text.setObjectName("hint")
            inner = QScrollArea()
            inner.setWidgetResizable(True)
            inner.setFrameShape(QFrame.NoFrame)
            inner.setWidget(text)
            page = QWidget()
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 0, 0, 0)
            page_layout.addWidget(inner)
            self._add_scroll_tab(tabs, page, f"没进书库（{len(self._loose)} 个）")
        if not tabs.count():
            tabs.addTab(QLabel("这次没有任何变化。"), "结果")

        self.buttons = QDialogButtonBox()
        if readonly:
            # 事后回看用：只有「知道了」，不提供再入库的入口
            self.ok_btn = None
            self.later_btn = None
            know = self.buttons.addButton("知道了", QDialogButtonBox.AcceptRole)
            know.clicked.connect(self.accept)
        elif self.good or self.bad:
            self.ok_btn = self.buttons.addButton("确认并入库", QDialogButtonBox.AcceptRole)
            self.ok_btn.clicked.connect(self._accept)
            self.later_btn = self.buttons.addButton("稍后再说（留给待确认中心）", QDialogButtonBox.RejectRole)
            self.later_btn.clicked.connect(self.reject)
        else:
            self.ok_btn = None
            self.later_btn = None
            know = self.buttons.addButton("知道了", QDialogButtonBox.AcceptRole)
            know.clicked.connect(self.accept)
        layout.addWidget(self.buttons)

        for table in (getattr(self, "good_table", None), getattr(self, "bad_table", None)):
            if table is not None:
                table.resizeRowsToContents()
                table.itemChanged.connect(lambda _item: self._refresh())
                if readonly:
                    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._refresh()
        self._fit_to_screen()

    @staticmethod
    def _add_scroll_tab(tabs: QTabWidget, page: QWidget, label: str) -> None:
        """标签页内容套一层滚动区：窗口被屏幕压矮时表格照样能滚着看完。"""
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setWidget(page)
        tabs.addTab(area, label)

    @staticmethod
    def _fit_table_height(table: QTableWidget) -> None:
        """表格高度贴着内容走：页面整体滚动，表格自己不出现第二个滚动条。"""
        table.resizeRowsToContents()
        height = (table.horizontalHeader().height() + 4
                  + sum(table.rowHeight(row) for row in range(table.rowCount())))
        table.setFixedHeight(max(80, height))
        table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.setMinimumWidth(0)

    def _collect_loose(self) -> list[str]:
        """重复 / 非小说 / 失败的清单，最多 200 条，够看清是哪几个文件。"""
        out: list[str] = []
        for key, label in (("duplicates", "重复已存在"), ("others", "判定非小说"), ("failed", "失败")):
            for item in (self.extras.get(key) or [])[:80]:
                name = item if isinstance(item, str) else (item.get("name") or item.get("path") or "")
                if name:
                    out.append(f"{label}：{name}")
        return out[:200]

    # ---------- 内部 ----------
    def _fit_to_screen(self) -> None:
        """小屏/高缩放下也保证整窗（含底部按钮）落在可用区域内，表格自己滚。"""
        fit_dialog_to_screen(self)

    @staticmethod
    def _style_table(table: QTableWidget, stretch_cols: list[int], fixed_cols: dict[int, int] | None = None) -> None:
        table.verticalHeader().setVisible(False)
        table.setSelectionMode(QAbstractItemView.NoSelection)   # 只改字，不用选行，避免高亮看着像选中要删
        header = table.horizontalHeader()
        for col in range(table.columnCount()):
            header.setSectionResizeMode(
                col, QHeaderView.Stretch if col in stretch_cols else QHeaderView.ResizeToContents)
        for col, width in (fixed_cols or {}).items():
            header.setSectionResizeMode(col, QHeaderView.Fixed)
            table.setColumnWidth(col, width)

    @staticmethod
    def _fill_row(table: QTableWidget, index: int, row: dict, offset: int = 0) -> None:
        title_item = QTableWidgetItem(row.get("title") or "")
        author_item = QTableWidgetItem(row.get("author") or "")
        completion_item = QTableWidgetItem(row.get("completion") or "")
        origin_item = QTableWidgetItem(row.get("origin") or row.get("file") or "")
        origin_item.setFlags(origin_item.flags() & ~Qt.ItemIsEditable)
        origin_item.setToolTip(f"入库名：{row.get('file', '')}")
        table.setItem(index, offset + 0, title_item)
        table.setItem(index, offset + 1, author_item)
        table.setItem(index, offset + 2, completion_item)
        table.setItem(index, offset + 3, origin_item)

    def _checked_count(self) -> int:
        picked = 0
        if self.bad:
            picked = sum(1 for i in range(len(self.bad)) if self._bad_checked(i))
        return len(self.good) + picked

    def _bad_checked(self, index: int) -> bool:
        item = self.bad_table.item(index, 0)
        return item is not None and item.checkState() == Qt.Checked

    def _refresh(self) -> None:
        if self.ok_btn is None:      # 这批没有新书，只有「知道了」
            return
        self.ok_btn.setText(f"确认并入库（{self._checked_count()} 本）")

    def _accept(self) -> None:
        for index in range(len(self.good)):
            title = (self.good_table.item(index, 0).text() if self.good_table.item(index, 0) else "").strip()
            if not title:
                QMessageBox.warning(self, "书名是空的",
                                    f"「直接入库」第 {index + 1} 行书名为空，填上再确认。")
                return
        for index in range(len(self.bad)):
            if not self._bad_checked(index):
                continue
            title = (self.bad_table.item(index, 1).text() if self.bad_table.item(index, 1) else "").strip()
            if not title:
                QMessageBox.warning(self, "书名是空的",
                                    f"「需要定夺」第 {index + 1} 行书名为空，填上再确认（或取消勾选）。")
                return
        self.accept()

    # ---------- 结果 ----------
    def confirmed_rows(self) -> list[dict]:
        rows = []
        for index, book in enumerate(self.good):
            rows.append(self._row_value(self.good_table, index, book, 0))
        for index, book in enumerate(self.bad):
            if self._bad_checked(index):
                rows.append(self._row_value(self.bad_table, index, book, 1))
        return rows

    @staticmethod
    def _row_value(table: QTableWidget, index: int, book: dict, offset: int) -> dict:
        title = (table.item(index, offset + 0).text() if table.item(index, offset + 0) else "").strip()
        author = (table.item(index, offset + 1).text() if table.item(index, offset + 1) else "").strip()
        completion = (table.item(index, offset + 2).text() if table.item(index, offset + 2) else "").strip()
        return {
            "book_id": book["book_id"],
            "title": title,
            "author": author,
            "completion": completion or book.get("completion") or "未知",
            "was_ok": bool(book.get("ok")),
        }


class EditBookDialog(QDialog):
    """单本编辑：书名 / 作者 / 完结。保存后本地文件按「书名-作者.txt」重命名。"""

    def __init__(self, info: dict, parent=None, on_view=None):
        super().__init__(parent)
        self.info = info
        self.on_view = on_view
        self.setWindowTitle("编辑信息")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(8)
        self.title = QLineEdit(info.get("title") or "")
        self.title.setFixedHeight(30)
        self.title.setPlaceholderText("名称（不能为空）")
        form.addRow("名称", self.title)
        self.author = QLineEdit(info.get("author") or "")
        self.author.setFixedHeight(30)
        self.author.setPlaceholderText("来源，留空表示未知")
        form.addRow("来源", self.author)
        self.completion = QComboBox()
        self.completion.setFixedHeight(30)
        self.completion.setFixedWidth(140)
        self.completion.addItems(["已完结", "未完结", "未知"])
        self.completion.setCurrentText(info.get("completion") or "未知")
        form.addRow("状态", self.completion)
        self.update_seq = QLineEdit(str(info.get("update_seq") or "") if info.get("update_seq") else "")
        self.update_seq.setFixedHeight(30)
        self.update_seq.setFixedWidth(140)
        self.update_seq.setPlaceholderText("版本号，如 205；留空表示不记")
        self.update_seq.setToolTip("名称里「更N」的 N。填了就当进行中处理；只用于排序/显示/云端覆盖判断")
        form.addRow("版本", self.update_seq)
        self.tags = QLineEdit("、".join(info.get("tags") or []))
        self.tags.setFixedHeight(30)
        self.tags.setPlaceholderText("分类，顿号/空格分隔，如：快穿、甜文、1V1")
        self.tags.setToolTip("识别出来的分类，可以手改；不认识的名字会先归到「其他」分组")
        form.addRow("分类", self.tags)
        self.summary = QPlainTextEdit(info.get("summary") or "")
        self.summary.setPlaceholderText("简介；留空就是没有")
        self.summary.setFixedHeight(96)
        form.addRow("简介", self.summary)
        layout.addLayout(form)

        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("保存后的文件名"))
        self.name_preview = QLabel("")
        self.name_preview.setObjectName("hint")
        self.name_preview.setWordWrap(True)
        name_row.addWidget(self.name_preview, 1)
        layout.addLayout(name_row)

        # 原始文件名（导入时登记的）：改名后想核对“这本来是哪个文件”就靠它，只读可复制
        originals = info.get("originals") or []
        if originals:
            orig_label = QLabel("原始文件名（导入时登记，只读）")
            layout.addWidget(orig_label)
            shown = originals[:3]
            lines = []
            for item in shown:
                name = (item.get("name") or "").strip()
                if len(name) > 70:
                    name = name[:70] + "…"
                fmt = (item.get("format") or "").upper()
                mark = "（当前版本）" if item.get("is_current") else ""
                lines.append(f"· {name}" + (f"　[{fmt}]" if fmt else "") + mark)
            if len(originals) > len(shown):
                lines.append(f"… 另外还有 {len(originals) - len(shown)} 个版本")
            orig_text = QLabel("\n".join(lines))
            orig_text.setObjectName("hint")
            orig_text.setWordWrap(True)
            orig_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
            orig_text.setToolTip("\n".join(item.get("name") or "" for item in originals))
            layout.addWidget(orig_text)

        local = info.get("local") or []
        cloud = info.get("cloud") or []
        notes: list[str] = []
        if info.get("local_exists"):
            exists = [item for item in local if item.get("exists")]
            notes.append("本地文件在：" + "、".join(Path(i["path"]).name for i in exists[:3]))
            notes.append("保存后会直接按新规范名重命名本地文件。")
        elif local:
            notes.append("本地文件记录在，但磁盘上已经不见了（可能被清理）。")
        else:
            notes.append("这本书目前没有本地文件。")
        if cloud:
            notes.append(
                "云端现在是旧文件名：" + "、".join(Path(c["path"]).name for c in cloud[:2])
                + "；勾选下面「同时改云端文件名」会在网盘上直接改名，不下载、不耗流量。"
            )
        if notes:
            hint = QLabel("\n".join("· " + n for n in notes))
            hint.setObjectName("hint")
            hint.setWordWrap(True)
            layout.addWidget(hint)

        self.cloud_rename = QCheckBox("同时改云端文件名（服务端改名，不耗流量）")
        self.cloud_rename.setChecked(bool(cloud))
        self.cloud_rename.setEnabled(bool(cloud))
        self.cloud_rename.setToolTip(
            "在网盘上直接把旧文件 MOVE 成新规范名，不下载、不重传；"
            "新名在云端已存在时跳过不动，不覆盖任何文件。"
        )
        layout.addWidget(self.cloud_rename)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("保存")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        if self.on_view is not None:
            view_btn = buttons.addButton("查看文件", QDialogButtonBox.ActionRole)
            view_btn.clicked.connect(self._view_file)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        for widget in (self.title, self.author):
            widget.textChanged.connect(self._update_preview)
        self.completion.currentTextChanged.connect(lambda _: self._update_preview())
        self._update_preview()

    def _view_file(self) -> None:
        if callable(self.on_view):
            self.on_view(self.info.get("book_id") or "")

    def _update_preview(self) -> None:
        from ..modules.naming import build_name

        title = self.title.text().strip()
        author = self.author.text().strip()
        if not title:
            self.name_preview.setText("（书名不能为空）")
            return
        fmt = "txt"
        for item in self.info.get("local") or []:
            if item.get("format"):
                fmt = item["format"]
                break
        try:
            name = build_name(title, author, [], "main", fmt)
        except Exception:  # noqa: BLE001
            name = f"{title}-{author}.{fmt}" if author else f"{title}.{fmt}"
        self.name_preview.setText(name)

    def _accept(self) -> None:
        if not self.title.text().strip():
            QMessageBox.warning(self, "书名为空", "书名不能为空，填上再保存。")
            return
        self.accept()

    def values(self) -> dict:
        return {
            "title": self.title.text().strip(),
            "author": self.author.text().strip(),
            "completion": self.completion.currentText(),
            "update_seq": self.update_seq.text().strip(),
            "tags": self.tags.text().strip(),
            "summary": self.summary.toPlainText().strip(),
        }

    def cloud_rename_enabled(self) -> bool:
        return bool(self.cloud_rename.isChecked())


class SplitBookDialog(QDialog):
    """把同名但内容不同的另一版拆成一本独立的书。

    书名、作者都相同（甚至都为空）时，系统不能自动判断是不是两本；由用户勾选确认
    并填区分标记，文件名按「书名 - 作者（标记）」生成，不自动加「（另本）」。

    2026-12-04：表格里点「拆成两本」到底拆的是哪一版，以前只看选中行、弹窗里又不写，
    很容易拆错。现在弹窗顶部明确列出「即将拆出」的文件（文件名/作者/字数/章节），
    并且可以直接在弹窗里改拆哪一版；原书留下的那版及其作者跟着重算。
    """

    def __init__(self, title: str, author: str, completion: str = "未知", parent=None,
                 original_author: str | None = None, versions: list[dict] | None = None,
                 split_file_id: str = ""):
        super().__init__(parent)
        self.setWindowTitle("拆成两本独立的书")
        self.resize(620, 470)
        self._book_title = title or ""
        self._book_author = author or ""
        self._files = list(versions or [])
        # 只有本地文件在的版本才拆得动；归档/纯云端那几版不给选，免得点了才报错。
        self._candidates = [
            f for f in self._files if f.get("path") and not f.get("archive_inner")
        ]
        self._original_title = title or ""
        # 拆当前版时，原书会改用另一版作为当前版；同名判断要用那一版的作者，
        # 不能继续拿整本还没更新的 Book.author。
        self._fallback_original_author = (author or "") if original_author is None else (original_author or "")
        self._original_author = self._fallback_original_author
        layout = QVBoxLayout(self)
        title_label = QLabel("这本书里的两版不是同一本？把其中一版拆出去，原书和拆出的书各自独立存在。")
        title_label.setObjectName("title")
        title_label.setWordWrap(True)
        layout.addWidget(title_label)

        # 即将拆出：先把「拆谁」摆在最上面，别让人猜。
        self.pick_box = QGroupBox("即将拆出去的这一版")
        pick_layout = QVBoxLayout(self.pick_box)
        self.version_combo = QComboBox()
        for item in self._candidates:
            self.version_combo.addItem(self._version_label(item), item.get("file_id"))
        if len(self._candidates) <= 1:
            self.version_combo.setEnabled(False)
        self.version_combo.currentIndexChanged.connect(self._on_version_changed)
        pick_layout.addWidget(self.version_combo)
        self.version_detail = QLabel("")
        self.version_detail.setObjectName("hint")
        self.version_detail.setWordWrap(True)
        pick_layout.addWidget(self.version_detail)
        self.keep_note = QLabel("")
        self.keep_note.setObjectName("hint")
        self.keep_note.setWordWrap(True)
        pick_layout.addWidget(self.keep_note)
        layout.addWidget(self.pick_box)

        hint = QLabel(
            "拆出的文件会按「书名 - 作者」重新命名，放进新书目录；两本以后各自上传/归档、互不覆盖。\n"
            "拆的是当前版时，原书会自动用另一版顶上当前版（上面那行写着会换成哪一版）。\n"
            "书名一样但作者不同时，用作者区分即可。书名、作者都一样（包括都为空）时，"
            "系统无法自动判断：请先勾选下面的确认，再填一个区分标记（版本名、编号或另一作者）。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        form = QFormLayout()
        self.title_edit = QLineEdit(title)
        self.title_edit.setFixedHeight(30)
        form.addRow("新书名", self.title_edit)
        self.author_edit = QLineEdit(author or "")
        self.author_edit.setFixedHeight(30)
        form.addRow("作者", self.author_edit)
        self.completion_box = QComboBox()
        self.completion_box.addItems(["已完结", "未完结", "未知"])
        self.completion_box.setCurrentText(completion if completion in ("已完结", "未完结", "未知") else "未知")
        form.addRow("完结状态", self.completion_box)
        layout.addLayout(form)

        self.confirm_two = QCheckBox("我确认这是两本不同的书，不是同一本的两个版本")
        self.confirm_two.setToolTip(
            "只在书名、作者都一样（或都为空）时需要；勾选后必须填区分标记。"
        )
        self.confirm_two.toggled.connect(self._on_confirm_toggled)
        layout.addWidget(self.confirm_two)
        self.tag_edit = QLineEdit()
        self.tag_edit.setFixedHeight(30)
        self.tag_edit.setPlaceholderText("例如：版本乙 / 2 / 另一作者")
        self.tag_edit.setToolTip(
            "书名、作者都一样时必填。会追加到文件名里，避免本地、云端、ZIP 同一路径互相覆盖；"
            "不建议再写「另本」。"
        )
        form2 = QFormLayout()
        form2.addRow("区分标记（同名同作者必填）", self.tag_edit)
        layout.addLayout(form2)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok_button = buttons.button(QDialogButtonBox.Ok)
        self.ok_button.setText("拆成两本")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        # 预选调用方传进来的那一版，然后把「拆谁 / 原书留谁」一次写清楚。
        if split_file_id:
            idx = self.version_combo.findData(split_file_id)
            if idx >= 0:
                self.version_combo.blockSignals(True)
                self.version_combo.setCurrentIndex(idx)
                self.version_combo.blockSignals(False)
        self._on_version_changed()

    # ---------- 拆哪一版 ----------
    @staticmethod
    def _human(size: int) -> str:
        size = int(size or 0)
        if size >= 1048576:
            return f"{size / 1048576:.1f} MB"
        if size >= 1024:
            return f"{size / 1024:.0f} KB"
        return f"{size} B"

    def _version_label(self, item: dict) -> str:
        name = (item.get("current_name") or item.get("original_name")
                or Path(item.get("path") or "").name or "（无文件名）")
        parts = [name]
        author = (item.get("file_author") or "").strip()
        parts.append(f"作者 {author}" if author else "作者未知")
        if item.get("chars"):
            parts.append(f"{item['chars'] / 10000:.1f} 万字")
        if item.get("chapter_count"):
            parts.append(f"{item['chapter_count']} 章")
        if item.get("is_current"):
            parts.append("当前版")
        return " · ".join(parts)

    def _pick_retained(self, files: list[dict], split_id: str) -> dict | None:
        """拆走当前版时，原书改用哪一版：优先有作者、有本地文件、字数多的。"""
        others = [f for f in files if f.get("file_id") != split_id]
        if not others:
            return None
        return max(
            others,
            key=lambda f: (
                bool((f.get("file_author") or f.get("book_author") or "").strip()),
                bool(f.get("path")),
                f.get("chars") or 0,
            ),
        )

    def selected_file_id(self) -> str:
        return str(self.version_combo.currentData() or "")

    def current_plan(self) -> dict:
        file_id = self.selected_file_id()
        item = next((f for f in self._candidates if f.get("file_id") == file_id), {})
        retained = None
        retained_author = ""
        original_author = self._book_author
        if item.get("is_current"):
            retained = self._pick_retained(self._files, file_id)
            retained_author = (retained or {}).get("file_author") or (retained or {}).get("book_author") or ""
            original_author = retained_author or self._book_author
        return {
            "file_id": file_id,
            "item": item,
            "retained": retained,
            "retained_author": retained_author,
            "original_author": original_author,
        }

    @staticmethod
    def _name_of(item: dict) -> str:
        return (item.get("current_name") or item.get("original_name")
                or Path(item.get("path") or "").name or "这一版")

    def _on_version_changed(self, _index: int = 0) -> None:
        if not self._candidates:
            self.version_detail.setText("这一组没有能拆的本地文件（都只剩云端/归档副本），拆不了。")
            self.keep_note.setText("")
            self.ok_button.setEnabled(False)
            return
        plan = self.current_plan()
        item, retained = plan["item"], plan["retained"]
        name = self._name_of(item)
        self.version_detail.setText(
            f"拆出去：{name}"
            + (f"，作者「{item.get('file_author')}」" if (item.get("file_author") or "").strip() else "，作者未知")
            + f"，{self._human(item.get('size'))}"
            + (f"，{item.get('chars') / 10000:.1f} 万字" if item.get("chars") else "")
            + (f"，{item.get('chapter_count')} 章" if item.get("chapter_count") else "")
            + (f"。原书会把「{self._name_of(retained)}」提升为当前版"
               if item.get("is_current") and retained else
               ("。原书保留当前版不动" if not item.get("is_current") else "。原书没有别的版本可留，不能拆这一版"))
        )
        self.keep_note.setText(
            f"原书之后叫：《{self._book_title}》，作者「{plan['original_author'] or '未知'}」"
            + ("（按留下来的那一版）" if item.get("is_current") and plan["retained_author"] else "")
        )
        self._original_author = plan["original_author"]
        if (item.get("file_author") or "").strip():
            self.author_edit.setText(item["file_author"])
        self.ok_button.setEnabled(bool(item.get("file_id")) and not (
            item.get("is_current") and retained is None))

    def _on_confirm_toggled(self, checked: bool) -> None:
        """勾了「确认是两本」就先把区分标记填上，别让人再猜该填什么。

        这个标记只影响文件名（避免两本同路径互相覆盖），默认给「另一版」；
        拆出的那一版作者为空时用「未署名」，看起来更像人写的。
        """
        if not checked or self.tag_edit.text().strip():
            return
        default = "未署名" if not self.author_edit.text().strip() else "另一版"
        self.tag_edit.setText(default)

    def _accept(self) -> None:
        new_title = self.title_edit.text().strip()
        new_author = self.author_edit.text().strip()
        if not new_title:
            QMessageBox.warning(self, "书名为空", "新书名不能为空。")
            return
        plan = self.current_plan()
        if plan["item"].get("is_current") and plan["retained"] is None:
            QMessageBox.warning(self, "不能拆这一版", "这一版是原书唯一的当前版，拆走后原书会没有正文。")
            return
        same_identity = (new_title == self._original_title
                         and new_author == self._original_author)
        if same_identity:
            if not self.confirm_two.isChecked():
                QMessageBox.warning(
                    self, "需要先确认",
                    "书名和作者都一样（可能都为空），系统无法自动判断。"
                    "如果确认是两本不同的书，请勾选「我确认这是两本不同的书」。",
                )
                return
            if not self.tag_edit.text().strip():
                QMessageBox.warning(
                    self, "缺少区分标记",
                    "书名和作者都一样时，必须填一个区分标记（版本名、编号或另一作者），"
                    "否则本地、云端、ZIP 会共用同一个路径。",
                )
                return
        self.accept()

    def values(self) -> dict:
        plan = self.current_plan()
        return {
            "file_id": plan["file_id"],
            "retained_file_id": (plan["retained"] or {}).get("file_id", ""),
            "retained_author": plan["retained_author"],
            "title": self.title_edit.text().strip(),
            "author": self.author_edit.text().strip(),
            "completion": self.completion_box.currentText(),
            "confirm_two_books": self.confirm_two.isChecked(),
            "distinguish_tag": self.tag_edit.text().strip(),
        }


class SerialUpdateDialog(QDialog):
    """连载/完结更新整批确认：一行一本，选留新版还是旧版；被舍弃的那版彻底删除。"""

    KEEP_NEW_PURGE = "保留新版（旧版彻底删除）"
    KEEP_OLD_PURGE = "保留旧版（新版彻底删除）"

    def __init__(self, rows: list[dict], parent=None):
        super().__init__(parent)
        self.rows = rows
        self.setWindowTitle(f"版本更新 · 这 {len(rows)} 本有新版本，留下哪版")
        need = 200 + 44 * len(rows) + 56
        self.resize(1120, min(need, 780))

        layout = QVBoxLayout(self)
        title = QLabel(f"这批导入里有 {len(rows)} 本出现了新版本")
        title.setObjectName("title")
        layout.addWidget(title)

        hint = QLabel(
            "连载「更N」和未完结→已完结都会列在这里。保留新版会：改完结状态、把新版传到对应云端目录、"
            "替换 ZIP 归档条目，并彻底删除旧版；保留旧版则彻底删除这次导入的新文件。"
            "\n不再保留两份版本，也不进回收站。默认留新版；新版字数或章节反而更少时，默认帮你选旧版。"
            "\n如果书名、作者一样但其实是两本不同的书，点「放入待处理（保留两版）」，"
            "到待整理页切「版本对比」后用「把另一版拆成新书」让两本共存。"
        )
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        layout.addWidget(hint)

        self.table = QTableWidget(len(rows), 6)
        self.table.setHorizontalHeaderLabels(
            ["书名", "作者", "当前版本", "新版本", "字数 / 章节", "保留哪版"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in (1, 2, 3, 4):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.Fixed)
        self.table.setColumnWidth(5, 264)

        self._boxes: list[QComboBox] = []
        for index, row in enumerate(rows):
            self.table.setItem(index, 0, QTableWidgetItem(row.get("title") or ""))
            self.table.setItem(index, 1, QTableWidgetItem(row.get("author") or ""))

            old = QTableWidgetItem(self._version_text(
                row.get("cur_seq"), row.get("cur_completion"), row.get("cur_chars")))
            old.setToolTip(row.get("cur_name") or "")
            self.table.setItem(index, 2, old)

            new = QTableWidgetItem(self._version_text(
                row.get("new_seq"), row.get("new_completion"), row.get("new_chars")))
            new.setToolTip(f"{row.get('new_name') or ''}\n{row.get('summary') or ''}")
            self.table.setItem(index, 3, new)

            delta_chars = (row.get("new_chars") or 0) - (row.get("cur_chars") or 0)
            delta_chap = (row.get("new_chapter") or 0) - (row.get("cur_chapter") or 0)
            delta = QTableWidgetItem(
                f"{'+' if delta_chars >= 0 else ''}{delta_chars:,} 字 / "
                f"{'+' if delta_chap >= 0 else ''}{delta_chap} 章"
            )
            delta.setFlags(delta.flags() & ~Qt.ItemIsEditable)
            if row.get("verdict") and "偏少" in row["verdict"]:
                delta.setToolTip(row["verdict"])
            self.table.setItem(index, 4, delta)

            box = QComboBox()
            box.setFixedHeight(28)
            box.addItems([self.KEEP_NEW_PURGE, self.KEEP_OLD_PURGE])
            # 旧版没写更号时，新版字数或章节更少就先留旧版，别默认把更完整的旧版删掉
            if serial_prefer_old(row):
                box.setCurrentIndex(1)
                box.setToolTip("旧版没写更号，新版字数或章节反而更少 —— 默认先留旧版，你看着定")
            if row.get("verdict") and "偏少" in row["verdict"]:
                box.setToolTip(row["verdict"])
            self.table.setCellWidget(index, 5, box)
            self._boxes.append(box)
            self.table.setRowHeight(index, 42)
        layout.addWidget(self.table, 1)

        bulk = QHBoxLayout()
        all_new = QPushButton("全部留新版")
        all_old = QPushButton("全部留旧版")
        all_new.clicked.connect(lambda: self._set_all(0))
        all_old.clicked.connect(lambda: self._set_all(1))
        bulk.addWidget(all_new)
        bulk.addWidget(all_old)
        bulk.addStretch(1)
        self.summary = QLabel("")
        self.summary.setObjectName("hint")
        bulk.addWidget(self.summary)
        layout.addLayout(bulk)

        buttons = QDialogButtonBox()
        ok = buttons.addButton("按这个处理", QDialogButtonBox.AcceptRole)
        skip = buttons.addButton("放入待处理（保留两版）", QDialogButtonBox.RejectRole)
        skip.setToolTip("先保留当前版和新版，放进待整理页；进去后可切「版本对比」逐版看清再定")
        self.mark_pending = False
        ok.clicked.connect(self.accept)
        skip.clicked.connect(self._request_pending)
        layout.addWidget(buttons)

        for box in self._boxes:
            box.currentIndexChanged.connect(lambda _: self._refresh())
        self._refresh()
        self._fit_to_screen()

    @staticmethod
    def _version_text(seq, completion, chars) -> str:
        head = f"更{seq}" if seq else "无更号"
        if completion:
            head = f"{completion}·{head}"
        return f"{head}　{int(chars or 0):,} 字"

    def _set_all(self, mode: int) -> None:
        for box in self._boxes:
            box.setCurrentIndex(mode)
        self._refresh()

    def _refresh(self) -> None:
        keep_new = sum(1 for box in self._boxes if box.currentIndex() == 0)
        self.summary.setText(f"留新版 {keep_new} 本 ｜ 留旧版 {len(self._boxes) - keep_new} 本")

    def _fit_to_screen(self) -> None:
        screen = self.parent().screen() if self.parent() is not None and hasattr(self.parent(), "screen") else None
        if screen is None:
            screen = QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        width = min(self.width(), max(760, avail.width() - 60))
        height = min(self.height(), max(460, avail.height() - 90))
        self.resize(width, height)
        self.move(avail.left() + max(0, (avail.width() - width) // 2),
                  avail.top() + max(0, (avail.height() - height) // 2))

    def _request_pending(self) -> None:
        """点「放入待处理」：标记后关闭，由主窗把这几本写进待整理。"""
        self.mark_pending = True
        self.reject()

    def choices(self) -> list[dict]:
        out = []
        for index, row in enumerate(self.rows):
            mode = self._boxes[index].currentIndex()  # 0=留新版，1=留旧版
            keep_new = mode == 0
            out.append({
                "book_id": row.get("book_id", ""),
                "new_file_id": row.get("new_file_id", ""),
                "cur_file_id": row.get("cur_file_id", ""),
                "keep_file_id": row.get("new_file_id", "") if keep_new else row.get("cur_file_id", ""),
                "drop_file_id": row.get("cur_file_id", "") if keep_new else row.get("new_file_id", ""),
                "completion": row.get("new_completion", "") if keep_new else row.get("cur_completion", ""),
                "is_completion_update": bool(row.get("is_completion_update")),
                "keep": "new" if keep_new else "old",
                "purge": True,
            })
        return out



class CompletionScanDialog(QDialog):
    """扫正文结尾判完结：先整库扫一遍，再分组勾选处置。

    判定只看文件最后一小段（本地 seek、归档包解条目），不会动正文，也不改别的字段；
    站点广告、整理者署名、文末「高潮/转折：」这类文案块先剥掉再判。

    分两个页签：
      · 完结 / 疑似完结：高置信的可直接写入「已完结」；拿不准的也可退回待处理，
        到待确认中心再人工判完结。
      · 残缺 / 截断：文件没收住，退回待处理待补全或重传。
    仍未知、读不到结尾的保持原样，不进任何表。
    """

    scan_progress = Signal(int, int)
    scan_done = Signal(object)
    scan_failed = Signal(str)

    HEADERS = ["写入", "书名", "作者", "现有", "建议", "置信度", "命中信号", "结尾片段"]
    ROW_CAP = 5000

    def __init__(self, ctx, parent=None, book_ids: list[str] | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self.book_ids = list(book_ids) if book_ids else None
        self._results: list[dict] = []
        self._checkable: dict[QTableWidget, dict[int, str]] = {}
        self._stop = False
        self._scanning = True
        self._active_status: str | None = None

        self.setWindowTitle("扫结尾判完结")
        self.setMinimumSize(880, 500)
        layout = QVBoxLayout(self)

        title = QLabel("读每本书的结尾，判断是不是已经完结")
        title.setObjectName("title")
        layout.addWidget(title)

        hint = QLabel(
            "只看文件最后一小段，不改正文、不改别的字段。\n"
            "「已完结」是高置信收尾，可直接写入「已完结」；「疑似完结」拿不准，可写入完结，也可退回待处理到待确认中心再人工判。\n"
            "「残缺 / 截断」结尾没收住，退回待处理待补全或重传；仍未知、读不到结尾的保持原样。"
        )
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        layout.addWidget(hint)

        self.summary = QLabel("正在读取每本书的结尾…")
        self.summary.setObjectName("hint")
        layout.addWidget(self.summary)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        filter_label = QLabel("现有状态")
        filter_label.setObjectName("hint")
        filter_row.addWidget(filter_label)
        self.status_filter = QComboBox()
        self.status_filter.setToolTip("按书当前的完结状态筛：未完结 / 未知；只作用于各分组列表。")
        self.status_filter.addItem("全部状态", "")
        self.status_filter.addItem("未完结", "未完结")
        self.status_filter.addItem("未知", "未知")
        self.status_filter.currentIndexChanged.connect(self._on_status_filter)
        filter_row.addWidget(self.status_filter)
        filter_row.addStretch(1)
        layout.addLayout(filter_row)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)

        # 页签 A：高置信已完结
        done_page = QWidget()
        done_layout = QVBoxLayout(done_page)
        done_layout.setContentsMargins(0, 0, 0, 0)
        self.done_table = self._make_table()
        done_layout.addWidget(self.done_table)
        done_btns = QHBoxLayout()
        self.done_all_btn = QPushButton("全选可处理")
        self.done_all_btn.clicked.connect(lambda: self._set_all(self.done_table, True))
        self.done_none_btn = QPushButton("全不选")
        self.done_none_btn.clicked.connect(lambda: self._set_all(self.done_table, False))
        done_btns.addWidget(self.done_all_btn)
        done_btns.addWidget(self.done_none_btn)
        done_btns.addStretch(1)
        self.apply_btn = QPushButton("写入已完结（0）")
        self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self._apply_done)
        done_btns.addWidget(self.apply_btn)
        done_layout.addLayout(done_btns)
        self.tabs.addTab(done_page, "已完结")

        # 页签 B：疑似完结（可写入完结，也可退回待处理）
        maybe_page = QWidget()
        maybe_layout = QVBoxLayout(maybe_page)
        maybe_layout.setContentsMargins(0, 0, 0, 0)
        self.maybe_table = self._make_table()
        maybe_layout.addWidget(self.maybe_table)
        maybe_btns = QHBoxLayout()
        self.maybe_all_btn = QPushButton("全选可处理")
        self.maybe_all_btn.clicked.connect(lambda: self._set_all(self.maybe_table, True))
        self.maybe_none_btn = QPushButton("全不选")
        self.maybe_none_btn.clicked.connect(lambda: self._set_all(self.maybe_table, False))
        maybe_btns.addWidget(self.maybe_all_btn)
        maybe_btns.addWidget(self.maybe_none_btn)
        maybe_btns.addStretch(1)
        self.maybe_pending_btn = QPushButton("送待处理（0）")
        self.maybe_pending_btn.setEnabled(False)
        self.maybe_pending_btn.clicked.connect(self._apply_done_pending)
        maybe_btns.addWidget(self.maybe_pending_btn)
        self.maybe_apply_btn = QPushButton("写入已完结（0）")
        self.maybe_apply_btn.setEnabled(False)
        self.maybe_apply_btn.clicked.connect(self._apply_maybe_done)
        maybe_btns.addWidget(self.maybe_apply_btn)
        maybe_layout.addLayout(maybe_btns)
        self.tabs.addTab(maybe_page, "疑似完结")

        # 页签 C：残缺 / 截断
        broken_page = QWidget()
        broken_layout = QVBoxLayout(broken_page)
        broken_layout.setContentsMargins(0, 0, 0, 0)
        self.broken_table = self._make_table()
        broken_layout.addWidget(self.broken_table)
        broken_btns = QHBoxLayout()
        self.broken_all_btn = QPushButton("全选")
        self.broken_all_btn.clicked.connect(lambda: self._set_all(self.broken_table, True))
        self.broken_none_btn = QPushButton("全不选")
        self.broken_none_btn.clicked.connect(lambda: self._set_all(self.broken_table, False))
        broken_btns.addWidget(self.broken_all_btn)
        broken_btns.addWidget(self.broken_none_btn)
        broken_btns.addStretch(1)
        self.broken_pending_btn = QPushButton("送待处理（0）")
        self.broken_pending_btn.setEnabled(False)
        self.broken_pending_btn.clicked.connect(self._apply_broken_pending)
        broken_btns.addWidget(self.broken_pending_btn)
        broken_layout.addLayout(broken_btns)
        self.tabs.addTab(broken_page, "残缺 / 截断")

        # 页签 D：仍未知 / 读不到结尾（保持原样，不勾不处置，仅列出供核对）
        unknown_page = QWidget()
        unknown_layout = QVBoxLayout(unknown_page)
        unknown_layout.setContentsMargins(0, 0, 0, 0)
        self.unknown_table = self._make_table()
        unknown_layout.addWidget(self.unknown_table)
        unknown_hint = QLabel("这类结尾没有给出足够线索，保持原样不改；可回到书库或下次再扫。")
        unknown_hint.setObjectName("hint")
        unknown_layout.addWidget(unknown_hint)
        self.tabs.addTab(unknown_page, "仍未知 / 读不到")

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.reject)
        layout.addWidget(close_btn)

        self.scan_progress.connect(self._on_progress)
        self.scan_done.connect(self._on_done)
        self.scan_failed.connect(self._on_failed)
        QTimer.singleShot(0, self._start_scan)
        self._fit_to_screen()

    def _make_table(self) -> QTableWidget:
        table = QTableWidget(0, len(self.HEADERS))
        table.setHorizontalHeaderLabels(self.HEADERS)
        table.verticalHeader().setVisible(False)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setWordWrap(False)
        header = table.horizontalHeader()
        for col in (0, 3, 4, 5):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Interactive)
        header.setSectionResizeMode(2, QHeaderView.Interactive)
        header.setSectionResizeMode(6, QHeaderView.Stretch)
        header.setSectionResizeMode(7, QHeaderView.Stretch)
        table.setColumnWidth(1, 210)
        table.setColumnWidth(2, 110)
        table.itemChanged.connect(self._on_item_changed)
        return table

    # ---------- 扫描 ----------
    def _start_scan(self) -> None:
        import threading

        from ..modules.completion_scan import scan

        mount_root = None
        try:
            mount_root = self.ctx.config.cloudreve_mount_root
            if callable(mount_root):
                mount_root = mount_root()
        except Exception:  # noqa: BLE001 - 挂载盘拿不到就只用本地/归档
            mount_root = None

        def work() -> None:
            try:
                rows = scan(
                    self.ctx.db,
                    progress=lambda done, total: self.scan_progress.emit(done, total),
                    should_stop=lambda: self._stop,
                    book_ids=self.book_ids,
                    mount_root=mount_root,
                )
                self.scan_done.emit(rows)
            except Exception as exc:  # noqa: BLE001
                self.scan_failed.emit(str(exc))

        threading.Thread(target=work, name="completion-scan", daemon=True).start()

    def _on_progress(self, done: int, total: int) -> None:
        self.summary.setText(f"正在读结尾… {done}/{total}")

    def _on_failed(self, message: str) -> None:
        self._scanning = False
        self.summary.setText(f"扫描失败：{message}")

    def _on_done(self, rows: object) -> None:
        self._results = list(rows or [])
        self._scanning = False
        self._rebuild()

    def _on_status_filter(self) -> None:
        self._active_status = self.status_filter.currentData() or None
        self._rebuild()

    # ---------- 表格 ----------
    def _rebuild(self) -> None:
        from ..modules.completion_scan import (
            BROKEN, MAYBE_DONE, SUGGEST_DONE, SUGGEST_UNKNOWN, SUGGEST_UNREADABLE,
            is_ongoing_book,
        )

        done_set = {SUGGEST_DONE}
        unknown_set = {SUGGEST_UNKNOWN, SUGGEST_UNREADABLE}
        counts: dict[str, int] = {}
        for row in self._results:
            counts[row["suggest"]] = counts.get(row["suggest"], 0) + 1
        order = ["已完结", "疑似已完结", "疑似正文已完（末章是番外）",
                 "疑似残缺", "疑似截断", "疑似短篇完本", "仍未知", "读不到结尾"]
        summary = "；".join(f"{key} {counts[key]}" for key in order if counts.get(key))
        total = len(self._results)
        self.summary.setText(f"扫描完成 {total} 本 → {summary}" if total else "没有需要判定的书")

        def _match_status(r: dict) -> bool:
            return self._active_status is None or (r.get("completion") or "未知") == self._active_status

        # 疑似完结只留状态未知、且不带连载更号的；未完结/更号的大概率没更完，不入疑似表。
        done_rows = [r for r in self._results if r["suggest"] in done_set and _match_status(r)]
        maybe_rows = [r for r in self._results if r["suggest"] in MAYBE_DONE
                      and not is_ongoing_book(r) and _match_status(r)]
        broken_rows = [r for r in self._results if r["suggest"] in BROKEN and _match_status(r)]
        unknown_rows = [r for r in self._results if r["suggest"] in unknown_set and _match_status(r)]
        capped = False
        for rows in (done_rows, maybe_rows, broken_rows, unknown_rows):
            if len(rows) > self.ROW_CAP:
                del rows[self.ROW_CAP:]
                capped = True
        if capped:
            self.summary.setText(self.summary.text() + f"（每页只画前 {self.ROW_CAP:,} 行）")

        self._fill_table(self.done_table, done_rows)
        self._fill_table(self.maybe_table, maybe_rows)
        self._fill_table(self.broken_table, broken_rows)
        self._fill_table(self.unknown_table, unknown_rows)
        self._update_apply_btn()

    def _fill_table(self, table: QTableWidget, rows: list[dict]) -> None:
        self._checkable[table] = {}
        table.blockSignals(True)  # 填表时每次 setItem 都会发 itemChanged，不挡会卡死
        table.setUpdatesEnabled(False)
        try:
            table.setRowCount(0)
            table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                self._fill_row(table, index, row)
        finally:
            table.setUpdatesEnabled(True)
            table.blockSignals(False)

    def _fill_row(self, table: QTableWidget, index: int, row: dict) -> None:
        from ..modules.completion_scan import BROKEN, WRITABLE

        suggest = row["suggest"]
        checkable = suggest in WRITABLE or suggest in BROKEN
        check = QTableWidgetItem("")
        if checkable:
            check.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            check.setCheckState(Qt.Checked if row["confidence"] >= 0.85 else Qt.Unchecked)
            self._checkable.setdefault(table, {})[index] = row["book_id"]
        else:
            check.setFlags(Qt.NoItemFlags)
            check.setText("—")
            check.setTextAlignment(Qt.AlignCenter)
        table.setItem(index, 0, check)

        cells = [
            row["title"], row["author"] or "（未知）", row["completion"],
            row["suggest"], f"{row['confidence']:.2f}", row["signal"], row["tail"],
        ]
        for offset, value in enumerate(cells, start=1):
            item = QTableWidgetItem(str(value))
            item.setToolTip(str(value))
            if offset == 1:
                item.setData(Qt.UserRole, row["book_id"])
            table.setItem(index, offset, item)
        table.setRowHeight(index, 24)

    def _set_all(self, table: QTableWidget, value: bool) -> None:
        state = Qt.Checked if value else Qt.Unchecked
        table.blockSignals(True)
        try:
            for index in self._checkable.get(table, {}):
                item = table.item(index, 0)
                if item:
                    item.setCheckState(state)
        finally:
            table.blockSignals(False)
        self._update_apply_btn()

    def _checked(self, table: QTableWidget, group: set[str]) -> list[dict]:
        by_id = {row["book_id"]: row for row in self._results}
        picked: list[dict] = []
        for index, book_id in self._checkable.get(table, {}).items():
            item = table.item(index, 0)
            if not item or item.checkState() != Qt.Checked:
                continue
            if book_id and book_id in by_id and by_id[book_id]["suggest"] in group:
                picked.append(by_id[book_id])
        return picked

    def _update_apply_btn(self) -> None:
        from ..modules.completion_scan import BROKEN, MAYBE_DONE, SUGGEST_DONE

        done_set = {SUGGEST_DONE}
        done = self._checked(self.done_table, done_set)
        maybe = self._checked(self.maybe_table, MAYBE_DONE)
        broken = self._checked(self.broken_table, BROKEN)
        self.apply_btn.setText(f"写入已完结（{len(done)}）")
        self.apply_btn.setEnabled(not self._scanning and len(done) > 0)
        self.maybe_apply_btn.setText(f"写入已完结（{len(maybe)}）")
        self.maybe_apply_btn.setEnabled(not self._scanning and len(maybe) > 0)
        self.maybe_pending_btn.setText(f"送待处理（{len(maybe)}）")
        self.maybe_pending_btn.setEnabled(not self._scanning and len(maybe) > 0)
        self.broken_pending_btn.setText(f"送待处理（{len(broken)}）")
        self.broken_pending_btn.setEnabled(not self._scanning and len(broken) > 0)

    def _on_item_changed(self, item=None) -> None:
        if item is not None and item.column() != 0:
            return
        self._update_apply_btn()

    # ---------- 写入 ----------
    def _dismiss(self, done_ids: list[str]) -> None:
        """把已成功处置的行移出待判定列表，刷新表格；弹窗保留不关闭。"""
        if not done_ids:
            return
        gone = set(done_ids)
        self._results = [row for row in self._results if row["book_id"] not in gone]
        self._rebuild()

    def _apply_done(self) -> None:
        from ..modules.completion_scan import SUGGEST_DONE, apply_results

        rows = self._checked(self.done_table, {SUGGEST_DONE})
        if not rows:
            return
        answer = QMessageBox.question(
            self, "写入完结状态",
            f"把这 {len(rows)} 本从「未完结/未知」改成「已完结」？\n"
            "只改完结状态，书名、作者、分类、文件都不会动。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
        )
        if answer != QMessageBox.Yes:
            return
        result = apply_results(self.ctx.library, rows)
        self._dismiss(result["changed_ids"])
        QMessageBox.information(
            self, "写入完成",
            f"已写入 {result['changed']} 本，失败 {result['failed']} 本。\n"
            "弹窗不会关闭，可继续勾选其他类别处置；都处理完再点「关闭」。",
        )

    def _apply_maybe_done(self) -> None:
        from ..modules.completion_scan import MAYBE_DONE, apply_results

        rows = self._checked(self.maybe_table, MAYBE_DONE)
        if not rows:
            return
        answer = QMessageBox.question(
            self, "写入完结状态",
            f"把这 {len(rows)} 本疑似完结的书改成「已完结」？\n"
            "只改完结状态，书名、作者、分类、文件都不会动。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
        )
        if answer != QMessageBox.Yes:
            return
        result = apply_results(self.ctx.library, rows)
        self._dismiss(result["changed_ids"])
        QMessageBox.information(
            self, "写入完成",
            f"已写入 {result['changed']} 本，失败 {result['failed']} 本。\n"
            "弹窗不会关闭，可继续勾选其他类别处置；都处理完再点「关闭」。",
        )

    def _apply_done_pending(self) -> None:
        from ..modules.completion_scan import MAYBE_DONE, send_to_pending

        rows = self._checked(self.maybe_table, MAYBE_DONE)
        if not rows:
            return
        answer = QMessageBox.question(
            self, "送待处理",
            f"把这 {len(rows)} 本疑似完结的书退回待处理（待确认中心）？\n"
            "文件不动，到待确认中心再人工判完结；书名、作者、完结状态都不改。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
        )
        if answer != QMessageBox.Yes:
            return
        result = send_to_pending(self.ctx.library, rows)
        self._dismiss(result["sent_ids"])
        QMessageBox.information(
            self, "已送待处理",
            f"已退回 {result['sent']} 本，失败 {result['failed']} 本。\n"
            "到待确认中心选中后点「改为已完结」即可定版。",
        )

    def _apply_broken_pending(self) -> None:
        from ..modules.completion_scan import BROKEN, send_to_pending

        rows = self._checked(self.broken_table, BROKEN)
        if not rows:
            return
        answer = QMessageBox.question(
            self, "送待处理",
            f"把这 {len(rows)} 本残缺/截断的书退回待处理（待确认中心）？\n"
            "文件不动，方便后续补全或重传；书名、作者、完结状态都不改。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
        )
        if answer != QMessageBox.Yes:
            return
        result = send_to_pending(self.ctx.library, rows)
        self._dismiss(result["sent_ids"])
        QMessageBox.information(
            self, "已送待处理",
            f"已退回 {result['sent']} 本，失败 {result['failed']} 本。\n"
            "弹窗不会关闭，可继续勾选其他类别处置；都处理完再点「关闭」。",
        )

    def _fit_to_screen(self) -> None:
        screen = self.parent().screen() if self.parent() is not None and hasattr(self.parent(), "screen") else None
        if screen is None:
            screen = QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        width = min(self.width(), max(760, avail.width() - 60))
        height = min(self.height(), max(460, avail.height() - 90))
        self.resize(width, height)
        self.move(avail.left() + max(0, (avail.width() - width) // 2),
                  avail.top() + max(0, (avail.height() - height) // 2))

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        self._stop = True
        super().closeEvent(event)

    def done(self, result: int) -> None:
        self._stop = True
        super().done(result)

