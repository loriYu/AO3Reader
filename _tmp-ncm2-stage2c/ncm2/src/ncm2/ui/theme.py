"""统一样式与主题管理（批次 A）。

口径：
- 界面采用低调中性的通用资料管理风格，不使用明显的阅读 / 书库类视觉符号；
- 本批次落地浅色主题；暗色主题以配色字典预留，切换接口已留，不在本批实现完整
  暗色打磨；
- 隐私 / 脱敏模式预留接口：本批次不实现完整脱敏体系，只暴露开关钩子，后续
  专题接入。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    """一套主题配色。"""

    window_bg: str
    panel_bg: str
    nav_bg: str
    nav_hover: str
    nav_active: str
    text: str
    text_muted: str
    border: str
    primary: str
    primary_text: str
    row_alt: str
    row_hover: str


LIGHT = Palette(
    window_bg="#f4f5f7",
    panel_bg="#ffffff",
    nav_bg="#eceef1",
    nav_hover="#e2e5ea",
    nav_active="#d7dde6",
    text="#1f2329",
    text_muted="#646a73",
    border="#d9dce1",
    primary="#3a6ea5",
    primary_text="#ffffff",
    row_alt="#f7f8fa",
    row_hover="#eef2f7",
)

# 预留暗色配色（批次 A 不启用，后续专题打磨）。
DARK = Palette(
    window_bg="#1e2023",
    panel_bg="#26282c",
    nav_bg="#222428",
    nav_hover="#2e3136",
    nav_active="#3a3e44",
    text="#e6e8eb",
    text_muted="#9aa0a8",
    border="#3a3d42",
    primary="#5b8fc4",
    primary_text="#ffffff",
    row_alt="#2a2c30",
    row_hover="#33363b",
)

_THEMES = {"light": LIGHT, "dark": DARK}


def palette(name: str = "light") -> Palette:
    return _THEMES.get(name, LIGHT)


def build_stylesheet(pal: Palette) -> str:
    """根据配色生成全局 QSS。"""
    return f"""
    QWidget {{
        color: {pal.text};
        font-size: 13px;
    }}
    QMainWindow, QDialog {{ background: {pal.window_bg}; }}
    #NavPanel {{
        background: {pal.nav_bg};
        border-right: 1px solid {pal.border};
    }}
    #NavButton {{
        background: transparent;
        border: none;
        text-align: left;
        padding: 10px 14px;
        border-radius: 6px;
        color: {pal.text};
    }}
    #NavButton:hover {{ background: {pal.nav_hover}; }}
    #NavButton:checked {{
        background: {pal.nav_active};
        color: {pal.text};
        font-weight: 600;
    }}
    #ContentPanel {{ background: {pal.window_bg}; }}
    QListWidget, QTableWidget, QTreeWidget {{
        background: {pal.panel_bg};
        border: 1px solid {pal.border};
        border-radius: 8px;
        padding: 2px;
    }}
    QListWidget::item {{ padding: 8px 10px; border-radius: 6px; }}
    QListWidget::item:hover {{ background: {pal.row_hover}; }}
    QListWidget::item:selected {{ background: {pal.nav_active}; }}
    QLineEdit, QComboBox, QSpinBox {{
        background: {pal.panel_bg};
        border: 1px solid {pal.border};
        border-radius: 6px;
        padding: 6px 8px;
    }}
    QPushButton {{
        background: {pal.panel_bg};
        border: 1px solid {pal.border};
        border-radius: 6px;
        padding: 6px 12px;
    }}
    QPushButton#Primary {{
        background: {pal.primary};
        color: {pal.primary_text};
        border: none;
    }}
    QLabel#Muted {{ color: {pal.text_muted}; }}
    QLabel#Title {{ font-size: 16px; font-weight: 600; }}
    QLabel#Stat {{ color: {pal.text_muted}; }}
    QHeaderView::section {{
        background: {pal.nav_bg};
        border: none;
        padding: 6px 8px;
        color: {pal.text_muted};
    }}
    """


class ThemeController:
    """主题与隐私模式的接入点（批次 A 预留扩展位）。"""

    def __init__(self, app) -> None:
        self._app = app
        self._theme = "light"
        self._privacy_mask = False

    def apply(self, theme: str = "light") -> None:
        self._theme = theme if theme in _THEMES else "light"
        self._app.setStyleSheet(build_stylesheet(palette(self._theme)))

    def set_privacy_mask(self, enabled: bool) -> None:
        """隐私 / 脱敏开关钩子（后续专题接入完整脱敏体系，本批不替换字段）。"""
        self._privacy_mask = bool(enabled)

    @property
    def privacy_mask_enabled(self) -> bool:
        return self._privacy_mask

    @property
    def theme_name(self) -> str:
        return self._theme
