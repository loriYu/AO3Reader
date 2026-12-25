"""离屏探查：各页面最小尺寸与主窗口实际尺寸，找出把窗口撑大的控件。"""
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
from novelcloud.ui.theme import QSS, install_fonts  # noqa: E402


def main() -> int:
    data_root = sys.argv[1] if len(sys.argv) > 1 else r"F:\NCM\dev\shot_seed\data"
    app = QApplication([])
    app.setStyle("Fusion")
    install_fonts(app)
    app.setStyleSheet(QSS)
    ctx = AppContext(Config(
        {"data_root": data_root, "min_free_gb": 0.2},
        path=Path(r"F:\NCM\dev\probe_sizes_config.json"),
    ))
    if ctx.vault.initialized():
        ctx.vault.unlock("master123")
    ctx.start_services()

    window = MainWindow(ctx)
    print("screen avail:", app.primaryScreen().availableGeometry())
    print("window.minimumSizeHint:", window.minimumSizeHint())
    print("window.sizeHint:", window.sizeHint())
    for name, page in window.pages:
        print(
            f"  page {name}: min={page.minimumSizeHint().width()}x{page.minimumSizeHint().height()}"
            f" hint={page.sizeHint().width()}x{page.sizeHint().height()}"
        )
    window.show()
    app.processEvents()
    print("after show size:", window.width(), "x", window.height())
    window.resize(1200, 660)
    app.processEvents()
    print("after resize:", window.width(), "x", window.height())
    window.timer.stop()
    window.hide()
    ctx.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
