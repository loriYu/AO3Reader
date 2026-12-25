"""更多操作抽屉：宽窗口下也必须一直有按钮，不能被 resize 清空。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from novelcloud.ui.library_widgets import LibraryActionBar, build_default_actions  # noqa: E402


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


class FakePage(QWidget):
    """只提供 build_default_actions 会用到的属性，全部是可调用占位。"""

    def __getattr__(self, name):
        if name.startswith("_"):
            return lambda *a, **k: None
        raise AttributeError(name)


def make_bar(width=1200):
    QApplication.instance() or QApplication([])
    page = FakePage()
    page.resize(width, 700)
    bar = LibraryActionBar(FakeCtx(), build_default_actions(page), parent=page)
    bar.setGeometry(0, 0, width, 44)
    page.show()
    bar.show()
    QApplication.processEvents()
    return bar, page


def drawer_ids(bar):
    ids = []
    for i in range(bar.drawer_grid.count()):
        w = bar.drawer_grid.itemAt(i).widget()
        if w is not None:
            ids.append(getattr(w, "action_id", None))
    return ids


def test_drawer_keeps_buttons_when_nothing_overflows():
    bar, page = make_bar(1200)
    bar._layout_overflow(force=True)
    first = drawer_ids(bar)
    assert first, "宽窗口下抽屉不该是空的"
    # 再甩两轮「没变化」的重排，历史上这里会把抽屉清空
    bar._layout_overflow()
    bar._layout_overflow()
    assert drawer_ids(bar) == first


def test_drawer_gets_overflow_buttons_when_narrow():
    bar, page = make_bar(1200)
    page.resize(980, 700)
    bar.setGeometry(0, 0, 790, 44)
    bar._layout_overflow(force=True)
    ids = drawer_ids(bar)
    assert "tail_complete" in ids


def test_hit_drawer_tolerates_non_widget_objects():
    """过滤器装在 QApplication 上时 obj 可能是 QWindow，不能碰 parentWidget() 抛异常。"""
    from PySide6.QtGui import QWindow

    bar, page = make_bar(1200)
    window = QWindow()
    assert bar._hit_drawer(window) is False
    assert bar._hit_drawer("not-a-widget") is False
    assert bar._hit_drawer(None) is False
    assert bar._hit_drawer(bar.more_btn) is True, "自己人仍然要认出来"


def test_event_filter_on_window_with_drawer_open_does_not_raise():
    """抽屉开着时，鼠标按下事件会喂到应用级过滤器，obj 可能是 QWindow（真机上报过 AttributeError）。"""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent, QWindow

    bar, page = make_bar(1200)
    bar.more_btn.setChecked(True)
    bar.drawer_open = True
    window = QWindow()
    event = QMouseEvent(
        QEvent.MouseButtonPress, QPointF(5, 5), QPointF(5, 5),
        Qt.LeftButton, Qt.LeftButton, Qt.NoModifier,
    )
    assert bar.eventFilter(window, event) is False
