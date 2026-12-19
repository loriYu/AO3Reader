"""批次 A 桌面 UI（PySide6）。

数据层在 ``ncm2.library``，本包只负责展示与交互；UI 不直连数据库、不提供
写回 / 删除入口。
"""

from .app import Ncm2Application, run
from .main_window import MainWindow

__all__ = ["Ncm2Application", "MainWindow", "run"]
