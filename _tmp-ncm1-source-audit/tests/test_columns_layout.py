"""书库列表列布局：显隐/顺序持久化、恢复默认、全隐藏保底。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication  # noqa: E402

from novelcloud.ui.library_widgets import LibraryTable, VirtualBookModel  # noqa: E402

HEADERS = ["名称", "来源", "完结", "分类", "字符", "大小", "版本", "条目",
           "同步", "导入日期", "格式", "星级", "已洗"]


class FakeConfig:
    def __init__(self):
        self.data = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value

    def save(self):
        pass


class FakeCtx:
    def __init__(self):
        self.config = FakeConfig()


def _formatter(row):
    return list(HEADERS), [""] * len(HEADERS), {}


def _make_table(ctx):
    QApplication.instance() or QApplication([])
    table = LibraryTable(None, ctx)
    model = VirtualBookModel(HEADERS, _formatter, table)
    table.setModel(model)
    table.set_header_texts(HEADERS)
    table.load_column_layout()
    return table


def _visible_order(table):
    header = table.horizontalHeader()
    visible = [i for i in range(len(HEADERS)) if not table.isColumnHidden(i)]
    return sorted(visible, key=lambda i: header.visualIndex(i))


def test_hide_and_order_persist_roundtrip():
    ctx = FakeCtx()
    t = _make_table(ctx)
    t._toggle_column(2, False)   # 隐藏 完结
    t._toggle_column(5, False)   # 隐藏 大小
    t.horizontalHeader().moveSection(0, 10)  # 名称挪到靠后
    t.save_column_layout()

    saved = ctx.config.get("library_columns")
    assert sorted(saved["hidden"]) == [2, 5]
    assert 2 not in saved["order"] and 5 not in saved["order"]
    assert 0 in saved["order"]

    # 新表按配置恢复
    t2 = _make_table(ctx)
    assert t2.isColumnHidden(2) and t2.isColumnHidden(5)
    assert _visible_order(t2) == saved["order"]


def test_reset_restores_default():
    ctx = FakeCtx()
    t = _make_table(ctx)
    t._toggle_column(2, False)
    t.horizontalHeader().moveSection(0, 10)
    t.save_column_layout()

    t._reset_column_layout()
    assert not any(t.isColumnHidden(i) for i in range(len(HEADERS)))
    assert _visible_order(t) == list(range(len(HEADERS)))
    saved = ctx.config.get("library_columns")
    assert saved["hidden"] == [] and saved["order"] == list(range(len(HEADERS)))


def test_last_column_cannot_be_hidden():
    ctx = FakeCtx()
    t = _make_table(ctx)
    # 逐列隐藏到只剩一列时，最后一列不允许再藏
    for i in range(len(HEADERS) - 1):
        t._toggle_column(i, False)
    visible = [i for i in range(len(HEADERS)) if not t.isColumnHidden(i)]
    assert len(visible) == 1
    last = visible[0]
    t._toggle_column(last, False)
    assert not t.isColumnHidden(last)
