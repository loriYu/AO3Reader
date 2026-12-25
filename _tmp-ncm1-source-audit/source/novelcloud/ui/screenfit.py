"""把弹窗夹回可用屏幕区域，超长内容自动加滚动条。

历史问题有两个：
1. 对话框被摆到屏幕外（父窗口居中 + 拔掉外接屏后仍按旧坐标出现），按钮点不到；
2. 文字很长时窗口被“夹”矮，正文后半截直接被裁掉，没有滚动条也看不到提示。
这里装一个 QApplication 级事件过滤器：任何窗口 Show 之后，在事件循环里
把它夹进所在屏幕的 availableGeometry；QMessageBox 正文过长时先把正文
换到 QScrollArea 里，再压窗口高度，保证信息能滚动看完。
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QMessageBox, QScrollArea, QWidget

MARGIN = 8          # 距离屏幕可用区留的边
WATCH_TYPES = (Qt.Dialog, Qt.Tool, Qt.Window)   # Popup/ToolTip 不碰，它们自己会贴边
LONG_TEXT = 600     # 超过这么多字的提示，正文会被包进滚动区
READABLE_W = 560    # 带滚动区的消息框给个能读的起点宽高
READABLE_H = 280


def wrap_long_message(widget: QWidget) -> bool:
    """把消息框里超长的正文包进 QScrollArea，屏幕小的时候能滚动看完。

    QMessageBox 的正文是普通 QLabel：窗口一压，后面的字就被裁掉，
    既没有滚动条也没有任何提示。这里把它换成可滚动的区域，返回是否改过。
    """
    if not isinstance(widget, QMessageBox):
        return False
    layout = widget.layout()
    if layout is None:
        return False
    changed = False
    for label in widget.findChildren(QLabel, options=Qt.FindDirectChildrenOnly):
        text = label.text() or ""
        # 图标那一格 text 是空的；QMessageBox 不一定开 wordWrap，不能靠它判断
        if len(text) < LONG_TEXT:
            continue
        index = layout.indexOf(label)
        if index < 0:
            continue
        row, col, row_span, col_span = layout.getItemPosition(index)
        layout.removeWidget(label)
        area = QScrollArea(widget)
        area.setObjectName("msgscroll")
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setMinimumHeight(120)
        area.setWidget(label)
        layout.addWidget(area, row, col, row_span, col_span)
        changed = True
    return changed


def fit_window(widget: QWidget) -> bool:
    """把一个窗口夹进屏幕可用区（必要时加滚动），返回是否真的改过。"""
    try:
        if widget is None or not widget.isVisible():
            return False
        if widget.windowType() not in WATCH_TYPES:
            return False
        if widget.isMinimized() or widget.isMaximized() or widget.isFullScreen():
            return False
        screen = widget.screen() or QApplication.primaryScreen()
        if screen is None:
            return False
        avail = screen.availableGeometry()
        max_w = max(320, avail.width() - 2 * MARGIN)
        max_h = max(240, avail.height() - 2 * MARGIN)

        # 1) 超高又没滚动条的消息框：先把正文包进滚动区
        wrapped = False
        if widget.sizeHint().height() > max_h and not widget.findChildren(QScrollArea):
            wrapped = wrap_long_message(widget)

        # 2) 已经带滚动区的消息框，Qt 排版会把它缩成一条，给个能读的尺寸且钉住
        has_scroll = isinstance(widget, QMessageBox) and bool(widget.findChildren(QScrollArea))
        if wrapped or has_scroll:
            base_w = min(max(widget.width(), READABLE_W), max_w)
            base_h = min(max(widget.height(), READABLE_H), max_h)
            widget.setMinimumSize(base_w, base_h)
            widget.resize(base_w, base_h)

        geo = widget.geometry()
        w = min(max(geo.width(), widget.minimumWidth()), max_w)
        h = min(max(geo.height(), widget.minimumHeight()), max_h)
        x, y = geo.x(), geo.y()
        if x + w > avail.right() - MARGIN:
            x = avail.right() - MARGIN - w
        if y + h > avail.bottom() - MARGIN:
            y = avail.bottom() - MARGIN - h
        if x < avail.left() + MARGIN:
            x = avail.left() + MARGIN
        if y < avail.top() + MARGIN:
            y = avail.top() + MARGIN

        if (w, h, x, y) == (geo.width(), geo.height(), geo.x(), geo.y()):
            return False
        widget.setGeometry(x, y, w, h)
        return True
    except Exception:  # noqa: BLE001
        return False


class ScreenFitFilter(QObject):
    """挂在 QApplication 上，窗口 Show 后立刻夹一次。"""

    def eventFilter(self, obj, event):  # noqa: N802 (Qt 命名)
        if event.type() == QEvent.Show and isinstance(obj, QWidget):
            if obj.isWindow() and obj.windowType() in WATCH_TYPES:
                QTimer.singleShot(0, lambda wid=obj: fit_window(wid))
                # 有的窗口在 show 之后才按内容调整尺寸/居中，150ms 再兜一次底
                QTimer.singleShot(150, lambda wid=obj: fit_window(wid))
        return False


def install(app: QApplication) -> ScreenFitFilter:
    """安装全局过滤器；重复调用会复用同一个实例。"""
    existing = getattr(app, "_screenfit_filter", None)
    if existing is not None:
        return existing
    filt = ScreenFitFilter(app)
    app.installEventFilter(filt)
    app._screenfit_filter = filt      # 保住引用，别被回收
    return filt
