"""主窗口：左侧导航 + 页面堆栈 + 状态栏统计。"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QStyle,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from ..constants import APP_NAME, APP_VERSION, ARCHIVE_EXTS
from ..core.logs import get_logger
from ..modules.rules import DEFAULTS_REVISION
from .dialogs import ImportConfirmDialog, SerialUpdateDialog
from .theme import apply_theme, current_mode, palette, resolve_mode
from .pages import (
    AccountsPage,
    ArchivePage,
    CloudReconcilePage,
    ConfirmPage,
    ImportPage,
    LibraryPage,
    LogsPage,
    PasswordPage,
    PendingDeletePage,
    PurgeQueuePage,
    RulesPage,
    SettingsPage,
    TasksPage,
    TrashPage,
)


class NavList(QListWidget):
    """去掉选中行底下那条 Fusion 焦点横线。"""

    def drawRow(self, painter, option, index):  # noqa: N802
        option.state &= ~QStyle.State_HasFocus
        super().drawRow(painter, option, index)


class MainWindow(QMainWindow):
    rules_changed_signal = Signal()
    mobile_sync_done = Signal(bool, str)
    publish_state = Signal(bool, object, str)

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle(f"{APP_NAME}  v{APP_VERSION}")
        self._fit_to_screen()
        self._theme_mode = str(self.ctx.config.get("theme_mode", "system") or "system")
        apply_theme(QApplication.instance(), self._theme_mode, self)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(10, 10, 10, 6)
        layout.setSpacing(10)

        side = QWidget()
        side.setFixedWidth(172)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(0, 2, 0, 2)
        side_layout.setSpacing(8)
        brand = QLabel(APP_NAME)
        brand.setObjectName("brand")
        brand_sub = QLabel("本地资料工作台")
        brand_sub.setObjectName("brandSub")
        side_layout.addWidget(brand)
        side_layout.addWidget(brand_sub)
        side_layout.addSpacing(6)

        self.nav = NavList()
        self.nav.setObjectName("nav")
        self.nav.setFrameShape(QFrame.NoFrame)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        side_layout.addWidget(self.nav, 1)
        side_bottom = QLabel(f"v{APP_VERSION} · 本地优先")
        side_bottom.setObjectName("sideBottom")
        side_layout.addWidget(side_bottom)
        layout.addWidget(side)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self.pages = [
            ("全部资料", LibraryPage(ctx)),
            ("导入队列", ImportPage(ctx)),
            ("任务进度", TasksPage(ctx)),
            ("待整理", ConfirmPage(ctx)),
            ("最近删除", TrashPage(ctx)),
            ("归档备份", ArchivePage(ctx)),
            ("待删除", PendingDeletePage(ctx)),
            ("待删队列", PurgeQueuePage(ctx)),
            ("云盘账户", AccountsPage(ctx)),
            ("云端对账", CloudReconcilePage(ctx)),
            ("密码库", PasswordPage(ctx)),
            ("规则与词库", RulesPage(ctx)),
            ("运行日志", LogsPage(ctx)),
            ("设置", SettingsPage(ctx)),
        ]
        for _name, page in self.pages:
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setFrameShape(QFrame.NoFrame)
            if isinstance(page, (LibraryPage, ConfirmPage)):
                # 这两页自己用表格横滚 + 常显纵滚：外层再出滚动条会把表格的竖条
                # 和底部按钮挤出窗口，表格也只能拿到一屏高。
                area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
                area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            else:
                area.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
                area.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            area.setWidget(page)
            self.stack.addWidget(area)

        self._nav_targets: dict[int, int] = {}
        self._build_nav()
        self.nav.currentRowChanged.connect(self._on_nav_changed)
        self.nav.setCurrentRow(next(iter(self._nav_targets)))

        # 系统深浅色变化时，只有「跟随系统」需要跟着重绘
        hints = QApplication.styleHints()
        if hasattr(hints, "colorSchemeChanged"):
            hints.colorSchemeChanged.connect(self._on_system_scheme)
        self._theme_poll = QTimer(self)
        self._theme_poll.setInterval(30_000)
        self._theme_poll.timeout.connect(self._poll_system_theme)
        self._theme_poll.start()

        # 目录不再自动发布：只定时看一眼「云端数据变了没」，变了才提醒用户点一下按钮。
        self._publish_timer = QTimer(self)
        self._publish_timer.setInterval(30_000)
        self._publish_timer.timeout.connect(self._check_publish_pending)
        self._publish_pending = False
        self._publish_checking = False
        self._publish_prompted_key = ""
        self._publish_prompt_open = False
        self._publish_prompt_shown = False
        self._publish_sig_cache: dict = {}
        self.publish_state.connect(self._apply_publish_state)
        self._publish_timer.start()

        tasks_page: TasksPage = dict((n, p) for n, p in self.pages)["任务进度"]
        tasks_page.goto_confirm.connect(self._goto_confirm)

        self.status_label = QLabel("")
        self.statusBar().addWidget(self.status_label)
        self.publish_hint = QPushButton("发布目录")
        self.publish_hint.setObjectName("publishHint")
        self.publish_hint.setFlat(True)
        self.publish_hint.setCursor(Qt.PointingHandCursor)
        self.publish_hint.setToolTip("云端数据有变动：手机索引 / HTML 索引还没跟上，点一下重新发布")
        self.publish_hint.setMaximumWidth(120)
        self.publish_hint.clicked.connect(self._publish_now)
        self.publish_hint.hide()
        self.statusBar().addPermanentWidget(self.publish_hint)

        self._confirm_prompt_open = False
        self._serial_prompt_open = False
        self._tick_busy = False
        self._tick_slow_logged = 0.0
        # 提示窗检查也要查库：版本更新/上传在写库时，这条 SELECT 会等写锁，
        # 之前实测卡了 20–28 秒，整个界面跟着冻住。改到后台线程算，算好下一跳再弹。
        self._prompt_result = None
        self._prompt_busy = False
        self._prompt_started_at = 0.0
        self._prompt_applied_sig = None
        # 底部统计：先出缓存，后台线程重算，算完下一跳再贴上去。
        # ctx.stats() 冷启动要 1.5 秒，放界面线程会让人以为卡死。
        self._stats_cache = None
        self._stats_result = None
        self._stats_busy = False
        self._stats_started_at = 0.0
        # 只对“最近 24 小时内完成、还没弹过”的导入任务弹核对窗。
        # 不能只认本次启动：导入刚跑完就重启，finished_at 早于启动时间，
        # 会被误当历史任务跳过，用户就再也看不到这批书的交代。
        # 任务时间落库用 UTC，这里的 cutoff 也必须用 UTC，否则会差 8 小时。
        self._prompt_since = time.strftime(
            "%Y-%m-%d %H:%M:%S", time.gmtime(time.time() - 24 * 3600)
        )

        self._rules_prompt_pending = False
        self._rules_prompt_open = False
        self._mobile_sync_running = False
        self._mobile_sync_progress: QProgressDialog | None = None
        self._rules_debounce = QTimer(self)
        self._rules_debounce.setSingleShot(True)
        self._rules_debounce.setInterval(700)
        self._rules_debounce.timeout.connect(self._prompt_rules_sync)
        self.rules_changed_signal.connect(self._schedule_rules_prompt)
        self.mobile_sync_done.connect(self._on_mobile_sync_done)
        # 规则页保存后由 AppContext 调这个信号；没有界面时 AppContext 会自己静默导出
        ctx.rules_ui_notifier = self.rules_changed_signal.emit
        # 程序升级带来新的默认规则（收藏前缀、题材方括号等）时，
        # 不经过规则页保存，所以这里单独补一次「是否同步手机 JS」的提醒。
        QTimer.singleShot(1200, self._notice_rules_version_on_start)

        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        # 首帧必须等窗口显示后再跑：_tick 可能会弹导入核对窗，
        # 在 show() 之前执行会让模态框挂在一个还没显示的主窗上，表现为“解锁后主界面空白/卡死”。
        QTimer.singleShot(0, self._tick)

        # 本地只做中转：定期把「云端已校验 + 过保留期」的副本清掉（含空文件夹）
        self.clean_timer = QTimer(self)
        self.clean_timer.setInterval(60 * 60 * 1000)   # 每小时扫一次
        self.clean_timer.timeout.connect(self._auto_clean)
        self.clean_timer.start()
        QTimer.singleShot(8000, self._auto_clean)      # 启动 8 秒后先扫一遍

        # 定时软件数据备份：每小时看一眼是否到期（daily/weekly/monthly）
        self.backup_timer = QTimer(self)
        self.backup_timer.setInterval(60 * 60 * 1000)
        self.backup_timer.timeout.connect(lambda: self.ctx.backup_if_due())
        self.backup_timer.start()

        # 托盘：关闭按钮收进托盘，不退出；从托盘菜单才真正退出
        self._tray_quit_requested = False
        self._quitting = False
        self._tray: QSystemTrayIcon | None = None
        if bool(self.ctx.config.get("minimize_to_tray", True)) and QSystemTrayIcon.isSystemTrayAvailable():
            self._setup_tray()
        # 上次归档被中断遗留的 .tmp.zip / _tmp 暂存，启动后顺手清掉
        try:
            ctx.archive.cleanup_tmp()
        except Exception:  # noqa: BLE001
            pass

    def _build_nav(self) -> None:
        section_font = QFont(self.font())
        section_font.setPointSize(8)
        section_font.setWeight(QFont.DemiBold)
        header_color = QColor(palette()["muted"])
        groups = [
            ("资料", ["全部资料", "导入队列", "任务进度", "待整理"]),
            ("资料库", ["归档备份", "最近删除", "待删除", "待删队列", "云盘账户", "云端对账", "密码库"]),
            ("系统", ["规则与词库", "运行日志", "设置"]),
        ]
        page_index = {name: i for i, (name, _page) in enumerate(self.pages)}
        for title, names in groups:
            item = QListWidgetItem(title)
            item.setFlags(Qt.ItemIsEnabled)
            item.setFont(section_font)
            item.setForeground(header_color)
            item.setSizeHint(QSize(0, 26))
            self.nav.addItem(item)
            for name in names:
                row = self.nav.count()
                nav_item = QListWidgetItem(name)
                nav_item.setSizeHint(QSize(0, 34))
                self.nav.addItem(nav_item)
                self._nav_targets[row] = page_index[name]

    def _on_nav_changed(self, row: int) -> None:
        target = self._nav_targets.get(row)
        if target is None:
            return
        self.stack.setCurrentIndex(target)
        # 切页就先取一次数据：以前全靠 2 秒一跳的 _tick，点进「待整理」会先看到空表，
        # 最多等两秒才出内容。有 on_shown 的页面自己决定是同步刷还是后台读。
        current = self.stack.currentWidget()
        page = current.widget() if isinstance(current, QScrollArea) else current
        shown_hook = getattr(page, "on_shown", None)
        if callable(shown_hook):
            try:
                shown_hook()
            except Exception:  # noqa: BLE001 - 切页失败不该挡住导航
                pass

    def apply_theme_mode(self, mode: str) -> None:
        self._theme_mode = mode if mode in ("light", "dark", "system") else "system"
        self.ctx.config.set("theme_mode", self._theme_mode)
        self.ctx.config.save()
        apply_theme(QApplication.instance(), self._theme_mode, self)
        self._repaint_theme_surfaces()

    def _on_system_scheme(self, _scheme=None) -> None:
        if self._theme_mode != "system":
            return
        apply_theme(QApplication.instance(), "system", self)
        self._repaint_theme_surfaces()

    def _poll_system_theme(self) -> None:
        if self._theme_mode != "system":
            return
        if resolve_mode("system") == current_mode():
            return
        apply_theme(QApplication.instance(), "system", self)
        self._repaint_theme_surfaces()

    def _publish_page(self) -> LibraryPage:
        return dict((n, p) for n, p in self.pages)["全部资料"]

    def _check_publish_pending(self) -> None:
        """云端数据变了就提醒一次，绝不自动发布。

        签名查询放后台线程：导入/上传正忙时数据库在写，读操作可能被锁住几秒，
        放在界面线程会直接把界面卡住（历史上「提示检查 16 秒」就是这么来的）。
        """
        if self._publish_checking or self._publish_prompt_open:
            return
        self._publish_checking = True

        def work():
            try:
                self.ctx.publish.baseline_if_empty()
                sig = self.ctx.publish.current_signature()
                key = self.ctx.library_index.signature_key(sig)
                published = self.ctx.publish.published_signature()
                pending = bool(published) and key != published
            except Exception:  # noqa: BLE001
                sig, key, pending = {}, "", False
            self.publish_state.emit(pending, sig, key)

        threading.Thread(target=work, name="publish-pending-check", daemon=True).start()

    def _apply_publish_state(self, pending: bool, sig: dict, key: str) -> None:
        self._publish_checking = False
        if not pending:
            if self._publish_pending:
                get_logger().info("目录已是最新，待更新提示收起")
            self._publish_pending = False
            self._publish_prompted_key = ""
            self.publish_hint.hide()
            return
        self._publish_pending = True
        self.publish_hint.show()
        last_at = str(self.ctx.config.get("publish_signature_at", "") or "")
        self.publish_hint.setText("目录待更新")
        self.publish_hint.setToolTip(
            "书库有改动，手机索引 / HTML 两份目录还没跟上。"
            + (f"上次更新：{last_at}。" if last_at else "")
            + "整理完点一下，两份一起更新，只上传这一次。")
        if key == self._publish_prompted_key:
            return
        self._publish_prompted_key = key
        self._publish_sig_cache = sig or {}
        # 一次运行只弹一次：后面再变就只留状态栏入口，别再打断人。
        if self._publish_prompt_shown:
            return
        # 设置里关掉「变化时弹窗」后只亮状态栏那颗按钮，不打断当前操作。
        try:
            prompt_enabled = bool(self.ctx.config.get("publish_prompt", True))
        except Exception:  # noqa: BLE001
            prompt_enabled = True
        if not prompt_enabled:
            get_logger().info("云端数据变了：按设置不弹窗，只亮状态栏「发布目录」入口")
            return
        self._publish_prompt_shown = True
        self._prompt_publish_change(sig or {})

    def _prompt_publish_change(self, sig: dict) -> None:
        self._publish_prompt_open = True
        try:
            box = QMessageBox(self)
            box.setWindowTitle("云端数据变了")
            box.setIcon(QMessageBox.Information)
            box.setText("云端的书目有变动，两份目录（手机索引 / HTML）还没更新。")
            box.setInformativeText(
                f"云端已验证文件 {sig.get('files', 0):,} 个，"
                f"{sig.get('bytes', 0) / 1073741824:.2f} GB；"
                f"最近一次校验 {str(sig.get('verified_at') or '-')[:19]}。\n"
                "现在发布一次吗？不发布也不影响下载，只是手机和浏览器看到的目录是旧的。"
            )
            now_btn = box.addButton("现在发布", QMessageBox.AcceptRole)
            later_btn = box.addButton("稍后（状态栏一直留着入口）", QMessageBox.RejectRole)
            box.setDefaultButton(now_btn)
            box.exec()
            if box.clickedButton() is now_btn:
                self._publish_now()
            else:
                get_logger().info("用户选择稍后发布目录（入口仍在状态栏）", extra={"chosen": later_btn.text()})
        finally:
            self._publish_prompt_open = False

    def _publish_now(self) -> None:
        page = self._publish_page()
        for row, target in self._nav_targets.items():
            if self.pages[target][0] == "全部资料":
                self.nav.setCurrentRow(row)
                break
        try:
            page._publish_catalogs()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "发布目录", f"启动发布失败：{exc}")

    def _db_mtime(self) -> float:
        try:
            return Path(self.ctx.config.db_path).stat().st_mtime
        except OSError:
            return 0.0

    def _repaint_theme_surfaces(self) -> None:
        """主题只重绘可见区域；不要遍历 1.1 万行去重建表格。"""
        for _name, page in self.pages:
            table = getattr(page, "table", None)
            if table is not None:
                try:
                    table.viewport().update()
                    table.horizontalHeader().viewport().update()
                except Exception:  # noqa: BLE001
                    pass

    def _rules_signature(self) -> str:
        """当前规则内容的指纹；规则文案/正则/词库有任何变化都会变。"""
        payload = {"lexicon": self.ctx.rules.lexicon, "rules": self.ctx.rules.rules}
        blob = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]

    def _notice_rules_version_on_start(self) -> None:
        """规则内容随程序升级变化时，提醒一次同步手机 JS；同一套规则只提醒一次。"""
        try:
            seen = int(self.ctx.config.get("mobile_script_rules_revision", 0) or 0)
        except (TypeError, ValueError):
            seen = 0
        signature = self._rules_signature()
        stored = str(self.ctx.config.get("mobile_script_rules_signature", "") or "")
        if seen >= DEFAULTS_REVISION and stored == signature:
            return
        self.ctx.config.set("mobile_script_rules_revision", DEFAULTS_REVISION)
        self.ctx.config.set("mobile_script_rules_signature", signature)
        self.ctx.config.save()
        self._schedule_rules_prompt()

    def _schedule_rules_prompt(self) -> None:
        """规则页保存后延迟一下再问：连续改几个词/正则只弹一次。"""
        self._rules_prompt_pending = True
        if self._mobile_sync_running:
            return
        self._rules_debounce.start()

    def _prompt_rules_sync(self) -> None:
        if not self._rules_prompt_pending:
            return
        if self._rules_prompt_open or self._mobile_sync_running:
            return
        self._rules_prompt_open = True
        self._rules_prompt_pending = False
        box = QMessageBox(self)
        box.setWindowTitle("规则已更新")
        box.setIcon(QMessageBox.Question)
        box.setText("电脑端的词库 / 正则规则有变动。")
        box.setInformativeText(
            "要把最新的手机版 Scriptable JS 重新生成，并上传到网盘「小说书库/手机脚本/小说云端管理器_手机版.js」吗？\n\n"
            "点一下「同步手机 JS」，手机端重新导入后，识别规则就和电脑端一致。"
        )
        sync_btn = box.addButton("同步手机 JS", QMessageBox.AcceptRole)
        box.addButton("稍后再说", QMessageBox.RejectRole)
        box.setDefaultButton(sync_btn)
        box.exec()
        clicked = box.clickedButton()
        self._rules_prompt_open = False
        if clicked is sync_btn:
            self._start_mobile_sync()
        else:
            self.statusBar().showMessage(
                "已跳过手机脚本同步；之后可在「全部资料 → 导出手机脚本」手动更新。", 8000
            )
        if self._rules_prompt_pending:
            QTimer.singleShot(500, self._prompt_rules_sync)

    def _start_mobile_sync(self) -> None:
        if self._mobile_sync_running:
            return
        self._mobile_sync_running = True
        progress = QProgressDialog("正在生成并上传手机脚本…", "", 0, 0, self)
        progress.setWindowTitle("同步手机脚本")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.show()
        self._mobile_sync_progress = progress
        try:
            self.ctx.mobile_script.export_async(
                callback=lambda ok, message: self.mobile_sync_done.emit(ok, message)
            )
        except Exception as exc:  # noqa: BLE001
            progress.close()
            self._mobile_sync_progress = None
            self._mobile_sync_running = False
            QMessageBox.warning(self, "同步手机脚本", f"启动同步失败：{exc}")

    def _on_mobile_sync_done(self, ok: bool, message: str) -> None:
        if self._mobile_sync_progress is not None:
            self._mobile_sync_progress.close()
            self._mobile_sync_progress = None
        self._mobile_sync_running = False
        if ok:
            self.ctx.config.set("mobile_script_rules_revision", DEFAULTS_REVISION)
            self.ctx.config.set("mobile_script_rules_signature", self._rules_signature())
            self.ctx.config.save()
            QMessageBox.information(self, "手机脚本已同步", message)
        else:
            QMessageBox.warning(
                self, "手机脚本同步失败",
                f"{message}\n\n电脑端规则已经保存；可以检查网盘账户后再点「全部资料 → 导出手机脚本」重试。",
            )
        if self._rules_prompt_pending:
            QTimer.singleShot(500, self._prompt_rules_sync)

    def _auto_clean(self) -> None:
        # 先处理归档保留期：只删「归档条目已校验 + 满 3 天」的本地副本。
        try:
            archived = self.ctx.archive.cleanup_archived_local()
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"归档延迟清理失败：{exc}")
            return
        if not self.ctx.config.get("auto_clean_local", True):
            return
        try:
            stats = self.ctx.cleanup.auto_clean()
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"自动清理失败：{exc}")
            return
        if archived.get("files"):
            self._tick()
            self.status_label.setText(
                f"已按 ZIP 归档保留期清理本地副本 {archived['files']} 个（书库与云端保留）"
            )
            return
        if stats["files"]:
            self._tick()
            self.status_label.setText(
                f"已自动清理本地中转副本 {stats['files']} 个（顺带删掉 {stats['dirs']} 个空文件夹，云端保留）"
            )

    def _fit_to_screen(self) -> None:
        """按屏幕可用区域自适应大小并居中，避免小屏上窗口超出屏幕看不见。"""
        screen = QApplication.primaryScreen()
        if screen is None:
            self.resize(1240, 800)
            return
        avail = screen.availableGeometry()
        width = min(1480, max(980, avail.width() - 70))
        height = min(900, max(640, avail.height() - 50))
        self.resize(width, height)
        self.move(
            avail.left() + max(0, (avail.width() - width) // 2),
            avail.top() + max(0, (avail.height() - height) // 2),
        )

    def _tick(self) -> None:
        # 有弹窗开着时别再刷新：导入任务正在写库，这时候读一次可能卡在 SQLite 锁上，
        # Windows 会把窗口标成「未响应」。弹窗关了下一跳自然接着跑。
        if self._tick_busy or QApplication.activeModalWidget() is not None:
            return
        self._tick_busy = True
        t0 = time.perf_counter()
        page_ms = stats_ms = 0.0
        try:
            current = self.stack.currentWidget()
            page = current.widget() if isinstance(current, QScrollArea) else current
            t1 = time.perf_counter()
            try:
                auto_refresh = getattr(page, "refresh_auto", None)
                if callable(auto_refresh):
                    auto_refresh()
                else:
                    page.refresh()
            except Exception:  # noqa: BLE001
                pass
            page_ms = (time.perf_counter() - t1) * 1000
            t1 = time.perf_counter()
            self._refresh_stats_label_async()
            stats_ms = (time.perf_counter() - t1) * 1000
            t1 = time.perf_counter()
            # 两个提示窗共用这一次查询：都没有待问的任务时，这条 SQL 一行都不返回。
            # 查询放后台，界面线程只取上一跳的结果。
            if self._prompt_result is not None:
                prompts = self._prompt_result
                self._prompt_result = None
                sig = tuple(
                    (p.get("task_id"), p.get("confirm_prompted"), p.get("serial_prompted"))
                    for p in prompts
                )
                if sig != self._prompt_applied_sig:
                    self._prompt_applied_sig = sig
                    self._prompt_import_confirm(prompts)
                    self._prompt_serial_updates(prompts)
            elif not self._prompt_busy and time.perf_counter() - self._prompt_started_at > 4.0:
                self._prompt_started_at = time.perf_counter()
                self._prompt_busy = True

                def work() -> None:
                    try:
                        rows = self.ctx.task_center.list_prompt_candidates(limit=60)
                        if rows:
                            self._prompt_result = rows
                    except Exception:  # noqa: BLE001
                        pass
                    finally:
                        self._prompt_busy = False

                threading.Thread(target=work, name="prompt-check", daemon=True).start()
            prompt_ms = (time.perf_counter() - t1) * 1000
        finally:
            self._tick_busy = False
        total_ms = (time.perf_counter() - t0) * 1000
        # 超过 300ms 的刷新记一条，下次卡的时候能直接看出是哪一段慢
        if total_ms > 300 and time.perf_counter() - self._tick_slow_logged > 30:
            self._tick_slow_logged = time.perf_counter()
            try:
                get_logger().warning(
                    f"界面刷新偏慢：{total_ms:.0f} ms（页面 {page_ms:.0f} ms / 统计 {stats_ms:.0f} ms"
                    f" / 提示检查 {prompt_ms:.0f} ms） 当前页 {type(page).__name__}"
                )
            except Exception:  # noqa: BLE001
                pass

    def _stats_text(self, stats: dict, queued: int) -> str:
        pending_note = f"（其中处理中 {queued}）" if queued else ""
        return (
            f"总资料 {stats.get('books', 0):,} 项   "
            f"待整理 {stats.get('pending_confirm', 0):,} 项{pending_note}   "
            f"未完成任务 {stats.get('tasks_open', 0)}   "
            f"已校验本地 {stats.get('local_files', 0):,}   "
            f"待上传文件 {stats.get('local_pending', 0):,}"
        )

    def _refresh_stats_label_async(self) -> None:
        """统计用「缓存先贴 + 后台线程重算」，别让 1.5 秒的聚合卡住界面。"""
        if self._stats_result is not None:
            self._stats_cache = self._stats_result
            self._stats_result = None
        if self._stats_cache is not None:
            self.status_label.setText(self._stats_text(*self._stats_cache))
        if self._stats_busy:
            return
        now = time.perf_counter()
        if now - self._stats_started_at < 5.0:
            return
        self._stats_started_at = now
        self._stats_busy = True

        def work() -> None:
            try:
                stats = self.ctx.stats()
                try:
                    queued = len(self.ctx.version_update.active_book_ids())
                except Exception:  # noqa: BLE001
                    queued = 0
                self._stats_result = (stats, queued)
            except Exception:  # noqa: BLE001
                pass
            finally:
                self._stats_busy = False

        threading.Thread(target=work, name="stats-refresh", daemon=True).start()

    @staticmethod
    def _merge_books(items: list[dict]) -> list[dict]:
        out: list[dict] = []
        seen: set[str] = set()
        for item in items:
            key = item.get("book_id") or item.get("title") or ""
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
        return out

    def _prompt_import_confirm(self, rows: list[dict] | None = None) -> None:
        """同一批导入（一次选多个 txt / 一次扫描）的书合成一次核对弹窗，不再一个文件一个窗。"""
        if self._confirm_prompt_open:
            return
        if rows is None:
            try:
                rows = self.ctx.task_center.list_prompt_candidates(limit=60)
            except Exception:  # noqa: BLE001
                return
        groups: dict[str, list[dict]] = {}
        for task in rows:
            if task.get("type") != "import":
                continue
            if task.get("confirm_prompted"):
                continue
            payload = task.get("payload") or {}
            if payload.get("confirm_prompted"):
                continue
            # 历史遗留的 success 任务不再补弹；同时避免它们每 2 秒把提示队列占满
            finished = str(task.get("finished_at") or task.get("created_at") or "")
            if finished and finished < self._prompt_since:
                continue
            key = payload.get("batch") or f"one:{task['task_id']}"
            groups.setdefault(key, []).append(task)

        # 同一批里还有没跑完的（pending/running/waiting_password），就先别弹，
        # 否则半批先弹一次、剩下几本永远不会再问。只在真有候选时才查这一次。
        busy_batches: set[str] = set()
        if groups:
            try:
                busy = self.ctx.task_center.list_tasks(
                    types=["import"],
                    statuses=["pending", "running", "waiting_password"],
                    limit=40,
                    with_payload=True,
                )
                busy_batches = {(t.get("payload") or {}).get("batch") for t in busy}
            except Exception:  # noqa: BLE001
                busy_batches = set()

        for key, group in groups.items():
            if key in busy_batches:
                continue    # 这一组还没跑完，下次 tick 再看；别拖住别的已完成的组
            books = self._merge_books([b for t in group
                                       for b in ((t.get("payload") or {}).get("review_books") or [])])
            # 一个任务（一个压缩包 / 一批 txt）导完，必须给一次交代，哪怕一本都没进来
            self._confirm_prompt_open = True
            try:
                self._run_import_confirm(group, books)
            finally:
                self._confirm_prompt_open = False
            return

    @staticmethod
    def _import_outcome_note(group: list[dict]) -> str:
        """这一组没有新书时，用一句话交代这批的结局（重复 / 非小说 / 失败）。"""
        payload = group[0].get("payload") or {}
        source = payload.get("source") or ""
        name = source.replace("\\", "/").rstrip("/").split("/")[-1] if source else "这批文件"
        if payload.get("serial_updates"):
            return ""      # 连载更新有自己的弹窗
        processed = payload.get("processed") or []
        dups = payload.get("duplicates") or []
        others = payload.get("others") or []
        failed = payload.get("failed") or []
        if not (processed or dups or others or failed):
            return ""
        bits = []
        if processed:
            bits.append(f"处理了 {len(processed)} 本")
        if dups:
            bits.append(f"{len(dups)} 本库里已经有（重复）")
        if others:
            bits.append(f"{len(others)} 本判定为非小说")
        if failed:
            bits.append(f"{len(failed)} 本失败")
        return f"{name}：没有需要核对的新书（" + "，".join(bits) + "）"

    @staticmethod
    def _import_extras(group: list[dict]) -> dict:
        """把这一批里没进书库的东西（重复 / 非小说 / 失败）凑到一起，弹窗里要列出来。"""
        extras: dict[str, list] = {"duplicates": [], "others": [], "failed": []}
        for task in group:
            payload = task.get("payload") or {}
            for key in extras:
                extras[key].extend(payload.get(key) or [])
        return extras

    def _run_import_confirm(self, group: list[dict], books: list[dict]) -> None:
        # 弹窗可能在解析完几秒后才出现；这期间待确认页里的书可能已经被改过/确认过。
        # 先拿数据库里的最新状态，避免弹窗还显示改名前的老书名。
        pending = {b["book_id"]: b for b in self.ctx.library.pending_books(fresh=True)}
        for row in books:
            if row.get("ok"):
                continue
            live = pending.get(row["book_id"])
            if live:
                row["title"] = live.get("title") or row.get("title") or ""
                row["author"] = live.get("author") or row.get("author") or ""
                row["completion"] = live.get("completion") or row.get("completion") or "未知"
                row["reason"] = live.get("confirm_reason") or row.get("reason") or ""
            else:
                # 已经不在待确认里了（用户先手动确认/移走了），这张旧清单不再列它
                row["_resolved"] = True
        books = [b for b in books if not b.get("_resolved")]
        originals = {b["book_id"]: b for b in books}

        note = ""
        if len(group) > 1:
            note = f"来源：本批 {len(group)} 个文件（一次选的，合起来核对一张表）"
        else:
            source = (group[0].get("payload") or {}).get("source") or ""
            name = source.replace("\\", "/").rstrip("/").split("/")[-1] if source else ""
            suffix = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
            if name and suffix in ARCHIVE_EXTS:
                note = f"来源：{name}（这一个压缩包，合起来交代）" if not books else f"来源：{name}（这个压缩包里的 {len(books)} 本）"
            elif name:
                note = f"来源：{name}"
        extras = self._import_extras(group)
        get_logger().info(
            "导入核对窗打开：%s｜直接入库 %s 本 / 待确认 %s 本 / 没进书库 %s 个",
            note or "（无来源）",
            len([b for b in books if b.get("ok")]),
            len([b for b in books if not b.get("ok")]),
            sum(len(v) for v in extras.values()),
        )
        dialog = ImportConfirmDialog(books, note, self, extras=extras)
        # 主窗最大化了也压不住它：不加置顶，弹窗偶尔会落到主窗后面，看起来就像「没弹」
        dialog.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        t_dialog = time.perf_counter()
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        get_logger().info(
            "导入核对窗关闭：%s｜用时 %.1fs｜点的是%s",
            note or "（无来源）", time.perf_counter() - t_dialog,
            "确认并入库" if accepted else "稍后再说/直接关掉",
        )
        picked = dialog.confirmed_rows() if accepted else []
        picked_ids = {row["book_id"] for row in picked}
        left = [b["book_id"] for b in books
                if not b.get("ok") and b["book_id"] in pending
                and b["book_id"] not in picked_ids]
        for task in group:
            self.ctx.task_center.mark_prompt(task["task_id"], "confirm")

        done, problems = 0, []
        deferred = 0
        for item in picked:
            original = originals.get(item["book_id"]) or {}
            unchanged_clean = (
                original.get("ok")
                and (item["title"], item["author"], item["completion"])
                == (original.get("title"), original.get("author"), original.get("completion"))
            )
            if unchanged_clean:
                # 直接入库的书已经在书库里，没改字就不用再走一遍确认/改名
                done += 1
                continue
            try:
                self.ctx.confirm_book(item["book_id"], item["title"], item["author"], item["completion"])
                if self.ctx.library.is_needs_confirm(item["book_id"]):
                    deferred += 1
                else:
                    done += 1
            except Exception as exc:  # noqa: BLE001
                problems.append(f"{item['title']}：{exc}")

        if not picked:
            if books:
                self.status_label.setText(f"这 {len(left)} 本留在待确认中心，随时可以再确认")
            else:
                extras = self._import_extras(group)
                handled = sum(len(v) for v in extras.values())
                self.status_label.setText(
                    f"本批没有需要入库的新书（{handled} 个文件：重复 / 非小说 / 失败，明细在任务中心）")
            return
        text = f"已确认入库 {done} 本"
        if deferred:
            text += f"，{deferred} 本只保存了书名/作者，版本冲突或重复问题还没处理，仍在待确认页"
        if left:
            text += f"，另外 {len(left)} 本留在待确认页"
        if problems:
            text += f"；{len(problems)} 本没成功"
            QMessageBox.warning(self, "部分没成功", text + "\n\n" + "\n".join(problems[:8]))
        else:
            self.status_label.setText(text)

    @staticmethod
    def _version_pending_reason(item: dict) -> str:
        """给待整理页一条能分类、能一眼看懂的版本差异原因。"""
        def label(completion, seq):
            head = f"更{seq}" if seq else "无更号"
            return f"{completion or '未知'}·{head}"

        cur = label(item.get("cur_completion"), item.get("cur_seq"))
        new = label(item.get("new_completion"), item.get("new_seq"))
        summary = (item.get("summary") or item.get("verdict") or "").strip()
        text = f"版本差异待比对：{cur} → {new}"
        if summary:
            text += f"；{summary}"
        return text[:255]

    def _prompt_serial_updates(self, rows: list[dict] | None = None) -> None:
        """整批导入跑完后，把这一批里「连载又更新了」的书合成一个列表，逐本选留新版还是旧版。"""
        if self._serial_prompt_open or self._confirm_prompt_open:
            return
        if rows is None:
            try:
                rows = self.ctx.task_center.list_prompt_candidates(limit=60)
            except Exception:  # noqa: BLE001
                return
        pending: dict[str, dict] = {}
        task_ids: list[str] = []
        for task in rows:
            if task.get("status") in ("pending", "running", "waiting_password", "waiting_confirm"):
                continue
            if task.get("serial_prompted"):
                continue
            # 和核对窗一样：历史任务不补弹，避免一启动就被几十本旧连载更新压住
            finished = str(task.get("finished_at") or task.get("created_at") or "")
            if finished and finished < self._prompt_since:
                continue
            payload = task.get("payload") or {}
            updates = payload.get("serial_updates") or []
            if not updates or payload.get("serial_prompted"):
                continue
            task_ids.append(task["task_id"])
            for item in updates:
                if not item.get("new_file_id"):
                    continue
                key = item.get("book_id") or item.get("title") or ""
                old = pending.get(key)
                if old is None or (item.get("new_seq") or 0) > (old.get("new_seq") or 0):
                    pending[key] = item      # 同一本书多批，只问最新的那次
        if not pending:
            return
        items = list(pending.values())
        self._serial_prompt_open = True
        try:
            dialog = SerialUpdateDialog(items, self)
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            pending_requested = bool(getattr(dialog, "mark_pending", False))
            choices = dialog.choices() if accepted else []
        finally:
            self._serial_prompt_open = False
        for task_id in task_ids:
            self.ctx.task_center.mark_prompt(task_id, "serial")
        if not accepted or not choices:
            if pending_requested:
                marked, problems = 0, []
                for item in items:
                    book_id = item.get("book_id") or ""
                    if not book_id:
                        continue
                    try:
                        self.ctx.library.flag_confirm(book_id, self._version_pending_reason(item))
                        marked += 1
                    except Exception as exc:  # noqa: BLE001
                        problems.append(f"{book_id}：{exc}")
                text = f"已把 {marked} 本放入待整理；进去切「版本对比」逐本看清再定"
                if problems:
                    QMessageBox.warning(self, "部分没放进待整理", "\n".join(problems[:8]))
                self.status_label.setText(text)
                self._goto_confirm()
                current = self.stack.currentWidget()
                page = current.widget() if isinstance(current, QScrollArea) else current
                try:
                    page.refresh()
                except Exception:  # noqa: BLE001
                    pass
            else:
                self.status_label.setText(
                    f"{len(items)} 本更新先放着，书库里能同时看到新旧两版")
            return

        submitted, deleted, problems = 0, 0, []
        for item in choices:
            try:
                if item.get("keep") == "old":
                    result = self.ctx.version_update.discard_candidate(item["drop_file_id"])
                    if result.get("deleted"):
                        deleted += 1
                    else:
                        problems.append(f"{item.get('book_id', '')}：{result.get('reason', '删除失败')}")
                    continue
                self.ctx.version_update.enqueue(
                    item["book_id"], item["keep_file_id"], item["drop_file_id"],
                    completion=item.get("completion", ""),
                )
                submitted += 1
            except Exception as exc:  # noqa: BLE001
                problems.append(f"{item.get('book_id', '')}：{exc}")
        text = f"已提交 {submitted} 本版本更新任务"
        if deleted:
            text += f"，舍弃新候选 {deleted} 本"
        text += "；进度和失败原因去「任务中心」看"
        if problems:
            QMessageBox.warning(self, "部分没处理成功", "\n".join(problems[:8]))
        self.status_label.setText(text)
        current = self.stack.currentWidget()
        page = current.widget() if isinstance(current, QScrollArea) else current
        try:
            page.refresh()
        except Exception:  # noqa: BLE001
            pass

    def _goto_confirm(self) -> None:
        for row, target in self._nav_targets.items():
            if self.pages[target][0] == "待整理":
                self.nav.setCurrentRow(row)
                break

    def _setup_tray(self) -> None:
        self._tray = QSystemTrayIcon(self)
        self._tray.setIcon(self.style().standardIcon(QStyle.SP_ComputerIcon))
        self._tray.setToolTip(APP_NAME)
        menu = QMenu()
        show_act = QAction("显示主窗口", self)
        show_act.triggered.connect(self._show_from_tray)
        menu.addAction(show_act)
        quit_act = QAction("退出", self)
        quit_act.triggered.connect(self._quit_from_tray)
        menu.addAction(quit_act)
        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    def _show_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.DoubleClick:
            self._show_from_tray()

    def _quit_from_tray(self) -> None:
        self._tray_quit_requested = True
        self.close()

    def closeEvent(self, event):  # noqa: N802
        # 已在退出流程里：closeAllWindows 再关到主窗口时直接放行，别二次弹确认框
        if self._quitting:
            event.accept()
            return
        # 托盘模式：点关闭按钮只收进托盘，不退出；托盘菜单「退出」才走下面的确认流程
        if self._tray is not None and not self._tray_quit_requested:
            self.hide()
            event.ignore()
            return
        # 主窗口可能正藏在托盘里：先提到前台，否则退出确认框会依附在隐藏窗口后面，
        # 看起来就是「右键退出没反应」。
        self.showNormal()
        self.raise_()
        self.activateWindow()
        running = [
            t for t in self.ctx.task_center.list_tasks(["running", "waiting_password", "waiting_confirm"], limit=50)
        ]
        text = "退出后任务会安全暂停并保存状态，下次启动自动恢复。确定退出？"
        if running:
            text = f"当前有 {len(running)} 个任务未完成。\n" + text
        if QMessageBox.question(self, "退出软件", text) != QMessageBox.Yes:
            event.ignore()
            return
        self._quitting = True
        self._stop_all_timers()
        if self._tray is not None:
            self._tray.hide()
        event.accept()
        # 关掉可能还开着的其它顶层窗口，再结束事件循环；避免主窗口关了、
        # 残留对话框把进程吊住、托盘图标悬在面板上。
        QApplication.closeAllWindows()
        QApplication.quit()

    def _stop_all_timers(self) -> None:
        for timer in (
            getattr(self, "timer", None),
            getattr(self, "clean_timer", None),
            getattr(self, "backup_timer", None),
            getattr(self, "_theme_poll", None),
            getattr(self, "_publish_timer", None),
        ):
            if timer is not None:
                timer.stop()
