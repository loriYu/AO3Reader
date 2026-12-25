"""日间纸面 / 夜间石墨双主题。

只换颜色 token，不换布局：同一套控件、同一套尺寸，切换时只重绘当前可见区域。
夜间使用系统原生标题栏，不伪造交通灯；Windows 下用 DWM 接口把标题栏切深色。
"""
from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path
from string import Template

_ASSET_DIR = Path(__file__).with_name("assets")

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyh.ttf",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
]

LIGHT = {
    "bg": "#FBFAF7",
    "surface": "#FFFFFF",
    "surface2": "#F4F2ED",
    "nav": "#F4F2ED",
    "text": "#1D1C1A",
    "muted": "#7C776D",
    "muted2": "#948E83",
    "border": "#D8D3C9",
    "border2": "#E0DBD1",
    "divider": "#E9E4DA",
    "header_bg": "#F3F0E9",
    "header_text": "#5F5A51",
    "header_border": "#D6D0C5",
    "accent": "#1D1C1A",
    "accent_text": "#FFFFFF",
    "nav_sel_bg": "#E9E5DC",
    "nav_sel_text": "#1D1C1A",
    "nav_sel_bar": "#1D1C1A",
    "btn_bg": "#FFFFFF",
    "btn_border": "#D8D3C9",
    "btn_text": "#2B2925",
    "input_bg": "#FFFFFF",
    "input_border": "#D8D3C9",
    "input_text": "#2B2925",
    "group_bg": "#FFFFFF",
    "scroll_bg": "#F4F2ED",
    "scroll_handle": "#C9C2B6",
    "selection_bg": "#E6DECC",
    "selection_text": "#1D1C1A",
    "seg_sel_bg": "#FFFFFF",
    "seg_sel_text": "#1D1C1A",
    "status_text": "#6F6B63",
    "failed_bg": "#FDECEA",
    "failed_text": "#B42318",
    "warn_bg": "#FFF7E6",
    "warn_text": "#8A5A00",
    "ok_text": "#1E8449",
    # 查重筛选选中态（同书/不同书/部分同/读不准）
    "v_same_bg": "#FDECE9",
    "v_same_fg": "#B42318",
    "v_diff_bg": "#E7F5EC",
    "v_diff_fg": "#1E8449",
    "v_mixed_bg": "#FFF3E0",
    "v_mixed_fg": "#B25C00",
    "v_unsure_bg": "#EDF1F7",
    "v_unsure_fg": "#4A5568",
}


DARK = {
    "bg": "#1A1B20",
    "surface": "#1D1F25",
    "surface2": "#202228",
    "nav": "#17181C",
    "text": "#DCDDE3",
    "muted": "#8E9097",
    "muted2": "#777982",
    "border": "#32353E",
    "border2": "#2C3038",
    "divider": "#272A31",
    "header_bg": "#272930",
    "header_text": "#B4B6BD",
    "header_border": "#3A3E48",
    "accent": "#0A84FF",
    "accent_text": "#FFFFFF",
    "nav_sel_bg": "#233F60",
    "nav_sel_text": "#D8EAFF",
    "nav_sel_bar": "#4DA3FF",
    "btn_bg": "#26282F",
    "btn_border": "#3A3D45",
    "btn_text": "#E1E1E4",
    "input_bg": "#202228",
    "input_border": "#33363F",
    "input_text": "#D0D1D5",
    "group_bg": "#1D1F25",
    "scroll_bg": "#1B1C21",
    "scroll_handle": "#4A4D57",
    "selection_bg": "#2B4B70",
    "selection_text": "#FFFFFF",
    "seg_sel_bg": "#2F4A6A",
    "seg_sel_text": "#F0F6FF",
    "status_text": "#8E9097",
    "failed_bg": "#3A2326",
    "failed_text": "#FFB4AB",
    "warn_bg": "#3A3020",
    "warn_text": "#FFD48A",
    "ok_text": "#6BD49A",
    # 查重筛选选中态（同书/不同书/部分同/读不准）
    "v_same_bg": "#3A2326",
    "v_same_fg": "#FFB4AB",
    "v_diff_bg": "#1E3328",
    "v_diff_fg": "#6BD49A",
    "v_mixed_bg": "#3A3020",
    "v_mixed_fg": "#FFD48A",
    "v_unsure_bg": "#2A2E38",
    "v_unsure_fg": "#AEB8C9",
}


_CURRENT_MODE = "light"
_CURRENT_MODE_RAW = "system"
_TITLEBAR_HOOK_INSTALLED = False


def install_fonts(app):
    """显式加载系统中文字体，避免某些环境下 Qt 找不到字体导致方块。"""
    from PySide6.QtGui import QFont, QFontDatabase

    family = "Microsoft YaHei UI"
    for path in FONT_CANDIDATES:
        if not os.path.exists(path):
            continue
        font_id = QFontDatabase.addApplicationFont(path)
        if font_id >= 0:
            families = QFontDatabase.applicationFontFamilies(font_id)
            if families:
                family = families[0]
                break
    app.setFont(QFont(family, 9))
    return family


def _windows_apps_dark() -> bool | None:
    if os.name != "nt":
        return None
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        )
        try:
            value, _kind = winreg.QueryValueEx(key, "AppsUseLightTheme")
        finally:
            key.Close()
        return int(value) == 0
    except Exception:  # noqa: BLE001
        return None


def system_dark() -> bool:
    """跟随系统深浅色；Qt 取不到时再读 Windows 的 AppsUseLightTheme。"""
    try:
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QGuiApplication.instance()
        if app is not None:
            hints = app.styleHints()
            scheme = hints.colorScheme()
            if hasattr(scheme, "name"):
                name = scheme.name
                if name == "Dark":
                    return True
                if name == "Light":
                    return False
            elif isinstance(scheme, int):
                if scheme == 2:
                    return True
                if scheme == 1:
                    return False
            palette = app.palette()
            return palette.window().color().lightness() < 128
    except Exception:  # noqa: BLE001
        pass
    detected = _windows_apps_dark()
    return bool(detected)


def resolve_mode(mode: str | None) -> str:
    if mode in ("light", "dark"):
        return mode
    return "dark" if system_dark() else "light"


def palette(mode: str | None = None) -> dict:
    if mode is None:
        mode = _CURRENT_MODE
    return DARK if resolve_mode(mode) == "dark" else LIGHT


def current_mode() -> str:
    return _CURRENT_MODE


QSS_TEMPLATE = Template(
    """
* { font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI"; font-size: 13px; }
QMainWindow, QWidget { background: $bg; color: $text; }
QLabel { background: transparent; }
QLabel#brand { font-size: 15px; font-weight: 700; color: $text; letter-spacing: .2px; }
QLabel#brandSub { font-size: 10px; color: $muted; letter-spacing: .08em; }
QLabel#sideBottom { font-size: 10px; color: $muted2; }
QLabel#title { font-size: 16px; font-weight: 650; color: $text; letter-spacing: 0; }
QLabel#pageSub { font-size: 10.5px; color: $muted; }
QLabel#hint { color: $muted; }
QLabel#stat { color: $muted; background: $surface; border: 1px solid $border; border-radius: 6px; padding: 3px 9px; }
QListWidget#nav { background: transparent; border: none; padding: 0; outline: none; }
QListWidget#nav::item { padding: 8px 11px; margin: 1px 0; border-radius: 7px; color: $text; }
QListWidget#nav::item:hover { background: $surface2; }
QListWidget#nav::item:selected {
    background: $nav_sel_bg; color: $nav_sel_text; font-weight: 600;
    border: none; border-left: 3px solid $nav_sel_bar; padding-left: 8px;
}
QPushButton {
    background: $btn_bg; border: 1px solid $btn_border; border-radius: 7px;
    padding: 5px 12px; min-height: 24px; color: $btn_text;
}
QPushButton:hover { border-color: $accent; }
QPushButton:pressed { background: $surface2; }
QPushButton:disabled { color: $muted2; background: $surface2; border-color: $border2; }
QPushButton#primary { background: $accent; color: $accent_text; border-color: $accent; font-weight: 600; }
QPushButton#primary:hover { border-color: $accent; }
QPushButton#primary:disabled { background: $surface2; color: $muted2; border-color: $border; }
QPushButton[cat="true"] {
    background: $btn_bg; color: $btn_text; border: 1px solid $btn_border;
    border-radius: 7px; padding: 5px 12px;
}
QPushButton[cat="true"]:hover { border-color: $accent; }
QPushButton[cat="true"]:checked {
    background: $accent; color: $accent_text; border-color: $accent; font-weight: 600;
}
QPushButton#customize { background: transparent; border: none; color: $muted; padding: 5px 8px; }
QPushButton#customize:hover { color: $text; background: $surface2; }
QPushButton#customize:checked { color: $nav_sel_text; background: $nav_sel_bg; border: 1px solid $nav_sel_bar; }
QFrame[sep="true"] { background: $border; border: none; }
QLabel#groupTag { color: $muted2; font-size: 11px; padding: 0 2px; }
QPushButton[dupfilter="all"]:checked { background: $accent; color: $accent_text; border-color: $accent; font-weight: 600; }
QPushButton[dupfilter="same"]:checked { background: $v_same_bg; color: $v_same_fg; border-color: $v_same_fg; font-weight: 600; }
QPushButton[dupfilter="diff"]:checked { background: $v_diff_bg; color: $v_diff_fg; border-color: $v_diff_fg; font-weight: 600; }
QPushButton[dupfilter="mixed"]:checked { background: $v_mixed_bg; color: $v_mixed_fg; border-color: $v_mixed_fg; font-weight: 600; }
QPushButton[dupfilter="unsure"]:checked { background: $v_unsure_bg; color: $v_unsure_fg; border-color: $v_unsure_fg; font-weight: 600; }
QPushButton[seg="true"] {
    background: transparent; border: none; border-radius: 5px; padding: 4px 11px;
    min-height: 22px; color: $text;
}
QPushButton[seg="true"]:hover { color: $text; background: $surface; }
QPushButton#segItem {
    background: transparent; border: none; border-radius: 5px; padding: 4px 11px;
    min-height: 22px; color: $text;
}
QPushButton#segActive {
    background: $seg_sel_bg; color: $seg_sel_text; font-weight: 600;
    border: none; border-radius: 5px; padding: 4px 11px; min-height: 22px;
}
QWidget#segmented { background: $surface2; border-radius: 7px; }
QWidget#actionBar { background: $surface2; border: 1px solid $border; border-radius: 10px; }
QWidget#actionDrawer { background: $surface; border: 1px solid $border; border-radius: 10px; }
QLabel#drawerHint { color: $muted; font-size: 11px; }
QTableWidget {
    background: $surface; alternate-background-color: $surface2;
    border: 1px solid $border; border-radius: 8px;
    gridline-color: $border2; selection-background-color: $selection_bg;
    selection-color: $selection_text;
}
QTableWidget::item { padding: 0 8px; }
QHeaderView::section {
    background: $header_bg; color: $header_text; font-weight: 600;
    border: none; border-right: 1px solid $header_border; border-bottom: 1px solid $header_border;
    padding: 0 8px; min-height: 32px;
}
QHeaderView::section:last { border-right: none; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {
    background: $input_bg; border: 1px solid $input_border; border-radius: 7px;
    padding: 5px 8px; color: $input_text; selection-background-color: $accent;
    selection-color: $accent_text;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus { border-color: $accent; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox::down-arrow {
    image: url("$chevron");
    width: 12px; height: 7px;
}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button { width: 0; border: none; }
QComboBox QAbstractItemView {
    background: $surface; color: $text; border: 1px solid $border;
    selection-background-color: $accent; selection-color: $accent_text;
}
QGroupBox {
    background: $group_bg; border: 1px solid $border; border-radius: 8px;
    margin-top: 12px; padding-top: 10px; color: $text;
}
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 4px; color: $text; font-weight: 600; }
QTabWidget::pane { border: 1px solid $border; border-radius: 8px; background: $surface; }
QTabBar::tab { background: $surface2; color: $muted; padding: 6px 12px; border: 1px solid $border; border-bottom: none; }
QTabBar::tab:selected { background: $surface; color: $text; }
QCheckBox, QRadioButton { background: transparent; color: $text; }
QStatusBar { background: $surface2; color: $status_text; border-top: 1px solid $border; }
QStatusBar::item { border: none; }
QSplitter::handle { background: transparent; }
QScrollArea { border: none; background: $bg; }
QScrollBar:vertical { width: 13px; background: $scroll_bg; border-left: 1px solid $border2; margin: 0; }
QScrollBar::handle:vertical { background: $scroll_handle; border-radius: 6px; min-height: 56px; margin: 2px; }
QScrollBar::handle:vertical:hover { background: $accent; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; width: 0; border: none; background: none; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { height: 13px; background: $scroll_bg; border-top: 1px solid $border2; margin: 0; }
QScrollBar::handle:horizontal { background: $scroll_handle; border-radius: 6px; min-width: 56px; margin: 2px; }
QScrollBar::handle:horizontal:hover { background: $accent; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; height: 0; border: none; background: none; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
QToolTip { background: $surface; color: $text; border: 1px solid $border; padding: 4px 6px; }
QMenu { background: $surface; color: $text; border: 1px solid $border; }
QMenu::item:selected { background: $accent; color: $accent_text; }
QMenu::item:disabled { color: $muted; }
QMenu::separator { height: 1px; background: $border; margin: 4px 8px; }
QProgressDialog { background: $bg; }
QMessageBox { background: $bg; }
QDialog { background: $bg; }
"""
)


def build_qss(mode: str | None = None) -> str:
    tokens = dict(palette(mode))
    tokens["chevron"] = (_ASSET_DIR / (
        "chevron-dark.png" if resolve_mode(mode or "system") == "dark" else "chevron-light.png"
    )).as_posix()
    return QSS_TEMPLATE.safe_substitute(tokens)


QSS = build_qss("light")


def make_palette(mode: str | None = None):
    """给 Fusion 一套同色系调色板，保证下拉、箭头、选中文字不会残留旧主题。"""
    from PySide6.QtGui import QColor, QPalette

    c = palette(mode)
    p = QPalette()
    roles = {
        QPalette.Window: c["bg"],
        QPalette.WindowText: c["text"],
        QPalette.Base: c["surface"],
        QPalette.AlternateBase: c["surface2"],
        QPalette.Text: c["text"],
        QPalette.Button: c["btn_bg"],
        QPalette.ButtonText: c["btn_text"],
        QPalette.Highlight: c["selection_bg"],
        QPalette.HighlightedText: c["selection_text"],
        QPalette.ToolTipBase: c["surface"],
        QPalette.ToolTipText: c["text"],
        QPalette.PlaceholderText: c["muted"],
    }
    for role, value in roles.items():
        p.setColor(role, QColor(value))
    p.setColor(QPalette.Disabled, QPalette.Text, QColor(c["muted2"]))
    p.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(c["muted2"]))
    return p


def _apply_titlebar(window, dark: bool) -> None:
    if os.name != "nt" or sys.platform != "win32":
        return
    try:
        hwnd = int(window.winId())
        if not hwnd:
            return
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):
            result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
            )
            if result == 0:
                break
    except Exception:  # noqa: BLE001
        pass


def apply_titlebar(window, mode: str | None = None) -> None:
    _apply_titlebar(window, resolve_mode(mode if mode is not None else _CURRENT_MODE_RAW) == "dark")


def install_titlebar_hook(app) -> None:
    """所有顶层窗口显示时自动应用/撤销深色原生标题栏。"""
    global _TITLEBAR_HOOK_INSTALLED
    if _TITLEBAR_HOOK_INSTALLED:
        return
    try:
        from PySide6.QtCore import QEvent, QObject
        from PySide6.QtWidgets import QDialog, QMainWindow
    except Exception:  # noqa: BLE001
        return

    class _TitlebarFilter(QObject):
        def eventFilter(self, obj, event):  # noqa: N802
            if event.type() == QEvent.Show and isinstance(obj, (QMainWindow, QDialog)):
                apply_titlebar(obj)
            return False

    filt = _TitlebarFilter(app)
    app.installEventFilter(filt)
    app._ncm_titlebar_filter = filt
    _TITLEBAR_HOOK_INSTALLED = True


def apply_theme(app, mode: str | None = None, window=None) -> str:
    """应用主题；返回实际解析出的 light/dark。"""
    global _CURRENT_MODE, _CURRENT_MODE_RAW
    _CURRENT_MODE_RAW = mode or "system"
    _CURRENT_MODE = resolve_mode(_CURRENT_MODE_RAW)
    if app is None:
        return _CURRENT_MODE
    app.setStyleSheet(build_qss(_CURRENT_MODE))
    try:
        app.setPalette(make_palette(_CURRENT_MODE))
    except Exception:  # noqa: BLE001
        pass
    install_titlebar_hook(app)
    if window is not None:
        apply_titlebar(window, _CURRENT_MODE)
    return _CURRENT_MODE
