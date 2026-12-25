"""可「下次不再提示」的弹窗。

用户抱怨的典型场景：点一次「用密码库重试」就弹一次「已重试」，
一晚上点十次就十个窗。这里给这类重复提示统一加一个勾选框，
勾了就写进 config 的 suppress_prompts，以后不再弹。
设置页可一键恢复。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

CONFIG_KEY = "suppress_prompts"
MAX_KEYS = 200          # 只留最近 200 条，避免长期无限增长
CHECK_TEXT = "下次不再显示这个提示（可在设置里恢复）"


# ---------------- 记录 ----------------
def keys(ctx) -> list[str]:
    raw = ctx.config.get(CONFIG_KEY, []) or []
    if isinstance(raw, str):
        return [raw]
    try:
        return [str(item) for item in raw]
    except TypeError:
        return []


def suppressed(ctx, key: str) -> bool:
    """这条提示是不是已经被用户勾过「不再显示」。"""
    return key in keys(ctx)


def remember(ctx, key: str) -> None:
    current = keys(ctx)
    if key in current:
        return
    current.append(key)
    ctx.config.set(CONFIG_KEY, current[-MAX_KEYS:])
    ctx.config.save()


def reset_all(ctx) -> int:
    """恢复所有已隐藏的提示，返回恢复了几条。"""
    current = keys(ctx)
    ctx.config.set(CONFIG_KEY, [])
    ctx.config.save()
    return len(current)


# ---------------- 弹窗 --------------
def _make_box(parent, title: str, text: str, icon, buttons, informative: str = ""):
    box = QMessageBox(parent if isinstance(parent, QWidget) else None)
    box.setWindowTitle(title)
    box.setIcon(icon)
    box.setText(text)
    if informative:
        box.setInformativeText(informative)
    box.setStandardButtons(buttons)
    check = QCheckBox(CHECK_TEXT)
    box.setCheckBox(check)
    return box, check


def notify_skip(parent, ctx, title: str, text: str, key: str, *,
                icon=QMessageBox.Information, informative: str = ""):
    """信息提示；已被勾「不再显示」时直接返回 False，什么都不弹。

    返回 True 表示这次真弹了。
    """
    if suppressed(ctx, key):
        return False
    box, check = _make_box(parent, title, text, icon, QMessageBox.Ok, informative)
    box.exec()
    if check.isChecked():
        remember(ctx, key)
    return True


def ask_skip(parent, ctx, title: str, text: str, key: str, *,
             default_yes: bool = True, informative: str = "",
             when_suppressed: bool | None = None) -> bool | None:
    """需要用户点「是/否」的确认框，带「下次不再显示」。

    一旦被勾过「不再显示」，就直接返回 when_suppressed（默认取 default_yes），
    调用方要保证这个默认动作是无损的。
    """
    if suppressed(ctx, key):
        return default_yes if when_suppressed is None else when_suppressed
    buttons = QMessageBox.Yes | QMessageBox.No
    box, check = _make_box(parent, title, text, QMessageBox.Question, buttons, informative)
    box.setDefaultButton(QMessageBox.Yes if default_yes else QMessageBox.No)
    box.exec()
    if check.isChecked():
        remember(ctx, key)
    return box.standardButton(box.clickedButton()) == QMessageBox.Yes


def ask_upload_confirm(parent, title: str, text: str, *,
                        check_text: str, informative: str = "") -> tuple[bool, bool]:
    """批量上传确认框，带「覆盖云端同名旧版」勾选。

    返回 (是否确认上传, 是否勾选覆盖旧版)。不勾选时，遇到同名旧版本仍会
    逐本停在冲突确认；勾选后本次入队的文件直接用本地当前版顶替云端旧版。
    """
    box = QMessageBox(parent if isinstance(parent, QWidget) else None)
    box.setWindowTitle(title)
    box.setIcon(QMessageBox.Question)
    box.setText(text)
    if informative:
        box.setInformativeText(informative)
    box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
    box.setDefaultButton(QMessageBox.No)
    check = QCheckBox(check_text)
    box.setCheckBox(check)
    box.exec()
    confirmed = box.standardButton(box.clickedButton()) == QMessageBox.Yes
    return confirmed, check.isChecked()


def report(parent, title: str, summary: str, sections=None, *, ctx=None,
           tag: str = "report") -> Path | None:
    """结果明细弹窗：装在可滚动文本框里，不会因为条数多被裁掉。

    ``sections`` 是 [(小标题, [每行一条])]，例如 [("跳过", ["书名：找不到源文件"])]。
    同时把全文另存一份到 logs 目录（传了 ctx 才有），方便事后回看。
    """
    blocks = [summary.strip()]
    for heading, lines in (sections or []):
        lines = [str(x) for x in (lines or [])]
        if not lines:
            continue
        blocks.append(f"{heading}（{len(lines)}）：")
        blocks.extend("  " + line for line in lines)
    body = "\n".join(blocks)

    saved: Path | None = None
    if ctx is not None:
        try:
            log_dir = ctx.config.dir("database") / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            saved = log_dir / f"{tag}-{datetime.now():%Y%m%d-%H%M%S}.txt"
            saved.write_text(f"{title}\n{datetime.now():%Y-%m-%d %H:%M:%S}\n\n{body}\n",
                             encoding="utf-8")
        except Exception:  # noqa: BLE001 - 存不下来也不能挡住结果
            saved = None

    dlg = QDialog(parent if isinstance(parent, QWidget) else None)
    dlg.setWindowTitle(title)
    layout = QVBoxLayout(dlg)
    layout.setContentsMargins(14, 12, 14, 10)
    head = QLabel(summary.strip().splitlines()[0] if summary.strip() else title)
    head.setWordWrap(True)
    head.setStyleSheet("font-weight:600;")
    layout.addWidget(head)

    view = QPlainTextEdit()
    view.setReadOnly(True)
    view.setPlainText(body)
    view.setLineWrapMode(QPlainTextEdit.NoWrap)
    view.setMinimumSize(760, 300)
    layout.addWidget(view, 1)

    row = QHBoxLayout()
    copy_btn = QPushButton("复制全部")
    copy_btn.clicked.connect(lambda: QGuiApplication.clipboard().setText(body))
    row.addWidget(copy_btn)
    if saved is not None:
        open_btn = QPushButton("打开记录文件")
        open_btn.clicked.connect(lambda: _open_path(saved))
        row.addWidget(open_btn)
        row.addWidget(QLabel(f"已存：{saved.name}"))
    row.addStretch(1)
    box = QDialogButtonBox(QDialogButtonBox.Ok)
    box.button(QDialogButtonBox.Ok).setText("关闭")
    box.accepted.connect(dlg.accept)
    row.addWidget(box)
    layout.addLayout(row)

    screen = QGuiApplication.primaryScreen()
    if screen is not None:
        avail = screen.availableGeometry()
        dlg.resize(min(860, int(avail.width() * 0.72)), min(560, int(avail.height() * 0.68)))
    dlg.exec()
    return saved


def _open_path(path: Path) -> None:
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
