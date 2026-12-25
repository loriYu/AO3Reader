"""程序入口：初始化上下文 → 解锁密码库 → 启动服务 → 打开主窗口。"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QLockFile, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

sys.path.insert(0, str(Path(__file__).resolve().parent))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.constants import APP_NAME, APP_VERSION  # noqa: E402
from novelcloud.ui.dialogs import VaultDialog  # noqa: E402
from novelcloud.ui.main_window import MainWindow  # noqa: E402
from novelcloud.ui.screenfit import install as install_screen_fit  # noqa: E402
from novelcloud.ui.theme import apply_theme, install_fonts  # noqa: E402

INSTANCE_KEY = "NovelCloudManager-single-instance"
# 进程级的硬锁：本地 socket 只能在事件循环里应答，另一个实例刚好在刷界面（2 秒卡一次）时
# 300ms 等不到应答就以为「没人开」，于是两个实例同时写一个库 → database is locked + 界面卡死。
_LOCK: QLockFile | None = None


def _acquire_instance_lock() -> bool:
    """拿进程锁。靠 pid 存活判陈旧，前一个进程被杀掉留下的锁会自动清掉。"""
    global _LOCK
    path = str(Path(tempfile.gettempdir()) / "NovelCloudManager.instance.lock")
    lock = QLockFile(path)
    lock.setStaleLockTime(0)          # 0 = 交给系统按 pid 判活，别用时间猜
    if lock.tryLock(0):
        _LOCK = lock
        return True
    return False


def _wake_existing() -> bool:
    """已有实例在跑就通知它把窗口调到前台，返回 True（本进程随后退出）。"""
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE_KEY)
    if not sock.waitForConnected(1200):
        return False
    sock.write(b"show")
    sock.waitForBytesWritten(300)
    sock.disconnectFromServer()
    return True


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setStyle("Fusion")
    install_fonts(app)
    # 所有窗口/弹窗 Show 之后夹回屏幕可用区，避免跑到屏幕外点不到按钮
    install_screen_fit(app)
    # 先按系统深浅色铺一层，保证解锁窗也有主题；读到用户设置后再精确套一次
    apply_theme(app, "system")

    # 单实例：重复双击时不再开第二个窗口，而是把已开的窗口拉到前台
    if not _acquire_instance_lock():
        woke = _wake_existing()
        if not woke:
            QMessageBox.information(
                None, "已经开着一个",
                "资料管理器已经在运行了（可能停在解锁窗口后面）。\n"
                "两个实例同时写一个库会锁库、界面也会一顿一顿的，先把那个窗口找出来吧。",
            )
        return 0

    server = QLocalServer()
    QLocalServer.removeServer(INSTANCE_KEY)
    server.listen(INSTANCE_KEY)

    holder: dict[str, object] = {}
    state = {"pending_wake": False}

    def _raise_ui() -> None:
        for key in ("window", "dialog"):
            target = holder.get(key)
            if target is None:
                continue
            try:
                target.showNormal()
                target.raise_()
                target.activateWindow()
            except Exception:  # noqa: BLE001
                pass

    def _on_new_connection() -> None:
        # 已经开着的实例可能还停在解锁窗（还没有主窗口）：两种都要拉出来，
        # 否则重复双击时新进程静默退出、老窗口又不露面，看起来就是「双击没反应」。
        # 如果这会儿连窗口都还没建好（刚启动的一两秒），先记下来，建好后马上拉前台。
        if holder.get("window") is None and holder.get("dialog") is None:
            state["pending_wake"] = True
        _raise_ui()
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.disconnectFromServer()

    server.newConnection.connect(_on_new_connection)

    ctx = AppContext()
    apply_theme(app, ctx.config.get("theme_mode", "system"))
    try:
        # 用户可在设置里关掉“启动时询问主密码”。关掉后直接进主界面，
        # 密码库保持锁定：书库、导入、整理都能用，只有用到密码库时才需要手动解锁。
        skip_vault = (
            ctx.vault.mode == "plain"
            or (
                ctx.vault.initialized()
                and not bool(ctx.config.get("vault_prompt_on_startup", True))
            )
        )
        if not skip_vault:
            dialog = VaultDialog(ctx)
            holder["dialog"] = dialog
            if state["pending_wake"]:
                state["pending_wake"] = False
                dialog.show()
            dialog.raise_()
            dialog.activateWindow()
            QTimer.singleShot(0, lambda: (dialog.raise_(), dialog.activateWindow()))
            if dialog.exec() != QDialog.Accepted:
                QMessageBox.information(None, "未解锁", "密码库未解锁，软件将退出。")
                return 1
            holder.pop("dialog", None)
        # 先把主界面画出来，再启动后台服务。
        # start_services() 会恢复中断的导入/解压任务，后台线程一上来就写库；
        # 如果先启动服务再构造主窗口，页面查询会撞上 SQLite 锁，
        # 主窗口就会卡在构造阶段，连 show() 都执行不到——表现就是“输完密码没窗口”。
        window = MainWindow(ctx)
        holder["window"] = window
        window.show()
        window.raise_()
        window.activateWindow()
        QTimer.singleShot(0, lambda: (window.raise_(), window.activateWindow()))
        QTimer.singleShot(0, ctx.start_services)
        return app.exec()
    finally:
        try:
            ctx.shutdown()
        except Exception:  # noqa: BLE001
            pass


def _fatal_report(exc: BaseException) -> None:
    """启动失败要说出来。pythonw 没有控制台，异常会静默蒸发的像「双击没反应」。"""
    import traceback

    detail = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    path = Path(tempfile.gettempdir()) / "ncm_startup_error.log"
    try:
        path.write_text(detail, encoding="utf-8")
    except Exception:  # noqa: BLE001
        path = None
    title = "启动失败"
    body = f"{type(exc).__name__}: {exc}"
    if path is not None:
        body += f"\n\n完整堆栈已写到：\n{path}"
    try:
        box = QApplication.instance()
        if box is None:
            QApplication([])
        QMessageBox.critical(None, title, body)
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    try:
        code = main()
    except SystemExit:
        raise
    except BaseException as exc:  # noqa: BLE001 —— pythonw 下必须自己兜
        _fatal_report(exc)
        raise SystemExit(1)
    raise SystemExit(code)
