"""导入完成弹窗：书多时窗口不能撑出屏幕，底部按钮必须在窗口里。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication, QTabWidget  # noqa: E402

from novelcloud.ui.dialogs import ImportConfirmDialog  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def make_books(good: int, bad: int) -> list[dict]:
    rows = [
        {"ok": True, "book_id": f"g{i}", "title": f"直接入库之书{i}",
         "author": "作者", "completion": "未知",
         "origin": f"《直接入库之书{i}》BY作者（古代 江湖 长篇）.txt",
         "file": f"直接入库之书{i}.txt"}
        for i in range(good)
    ]
    rows += [
        {"ok": False, "book_id": f"b{i}", "title": f"待确认之书{i}", "author": "",
         "completion": "未知", "origin": f"《待确认之书{i}》.txt",
         "file": f"待确认之书{i}.txt", "reason": "作者缺失（允许留空，不猜测）"}
        for i in range(bad)
    ]
    return rows


def test_dialog_keeps_buttons_inside_screen(qapp):
    dlg = ImportConfirmDialog(
        make_books(12, 14),
        source_note="来源：武侠耽美.zip（这个压缩包里的 26 本）",
        extras={"duplicates": [f"重复已存在：书{i}.txt" for i in range(6)],
                "others": [f"判定非小说：第{i}章.txt" for i in range(30)]},
    )
    dlg.show()
    qapp.processEvents()
    avail = qapp.primaryScreen().availableGeometry()
    assert dlg.height() <= avail.height(), "窗口不能比屏幕还高"
    assert dlg.buttons.geometry().bottom() <= dlg.height(), "底部按钮必须在窗口内"
    assert dlg.good_table.rowCount() == 12
    assert dlg.bad_table.rowCount() == 14
    dlg.close()


def test_dialog_small_batch_uses_tabs(qapp):
    """两三本时用标签页分三块，窗口不为内容无限长高。"""
    dlg = ImportConfirmDialog(make_books(2, 1))
    dlg.show()
    qapp.processEvents()
    assert dlg.good_table.rowCount() == 2
    tabs = dlg.findChild(QTabWidget)
    assert tabs is not None and tabs.count() == 2, "直接入库 / 待确认 两块各一页"
    avail = qapp.primaryScreen().availableGeometry()
    assert dlg.height() <= avail.height()
    dlg.close()
