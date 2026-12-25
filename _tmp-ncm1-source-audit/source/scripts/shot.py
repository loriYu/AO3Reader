"""离屏渲染主窗口截图，用于检查界面排版（不弹出真实窗口）。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication  # noqa: E402

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.ui.main_window import MainWindow  # noqa: E402
from novelcloud.ui.theme import apply_theme, install_fonts  # noqa: E402


def main() -> int:
    data_root = sys.argv[1] if len(sys.argv) > 1 else r"F:\NCM\dev\selftest\data"
    out_dir = Path(sys.argv[2] if len(sys.argv) > 2 else r"F:\NCM\dev\shots")
    out_dir.mkdir(parents=True, exist_ok=True)

    app = QApplication([])
    app.setStyle("Fusion")
    print("font:", install_fonts(app))
    apply_theme(app, "light")
    ctx = AppContext(Config(
        {"data_root": data_root, "min_free_gb": 0.2},
        path=Path(r"F:\NCM\dev\shot_py_config.json"),
    ))
    if ctx.vault.initialized():
        ctx.vault.unlock("master123")
    ctx.start_services()

    window = MainWindow(ctx)
    window.resize(1480, 900)
    window.show()
    app.processEvents()

    for index in (0, 1, 2, 3, 4, 5):
        row = next((r for r, target in window._nav_targets.items() if target == index), 0)
        window.nav.setCurrentRow(row)
        app.processEvents()
        area = window.stack.currentWidget()
        page = area.widget() if hasattr(area, "widget") and hasattr(area, "setWidgetResizable") else area
        page.refresh()
        app.processEvents()
        name = window.pages[index][0].replace("/", "_")
        window.grab().save(str(out_dir / f"shot_{index}_{name}.png"))
        print("shot:", name)

    window.timer.stop()
    window.hide()
    ctx.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
