"""应用装配（批次 A）。

把基础层 ``AppContext``、隔离数据库、只读读者层与主窗口装配到一起。

口径：
- 只装配隔离库连接与只读读者；不接云端、不提供写回 / 删除入口；
- 安全执行入口按基础层方式装配，批次 A 不发起受保护副作用操作；
- 内测样例数据不自动播种，需显式 ``seed=True``（仅写隔离库）。
"""

from __future__ import annotations

import sys
from typing import Sequence

from PySide6.QtWidgets import QApplication

from ..context import AppContext
from ..core.hash_service import HashService
from ..core.path_guard import PathGuard
from ..library.archive_probe import ArchiveProbe
from ..library.archive_service import ArchiveService, build_archive_handler
from ..library.ingest import IngestService, build_import_handler
from ..library.reader import HistoryReader, LibraryReader
from ..library.seed import seed_sample
from ..library.tasks_reader import TaskReader
from ..library.writer import LibraryWriter
from ..tasks import GrantedTaskService, TaskRecovery, TaskRepository, TaskScheduler
from .main_window import MainWindow
from .theme import ThemeController


class Ncm2Application:
    """批次 A 桌面应用装配对象。"""

    def __init__(
        self,
        argv: Sequence[str] | None = None,
        *,
        seed: bool = False,
        context: AppContext | None = None,
    ) -> None:
        self.app = QApplication.instance() or QApplication(
            list(argv) if argv is not None else sys.argv
        )
        self.context = context or AppContext()

        db = self.context.attach_database()
        # D3 启动恢复：数据库装配后先实例化授权服务并完成重启失效，恢复成功后
        # 再开放授权入口；恢复失败向上抛出、失败关闭。先于 protected entry /
        # 读者 / 写回 / 归档 / 调度器等任何业务入口装配。
        self.context.attach_grant_service(db)
        self.context.attach_protected_entry(db)
        entry = self.context.get("entry")

        if seed:
            seed_sample(db)

        self.library_reader = LibraryReader(db)
        self.history_reader = HistoryReader(db)
        # 归档副本只读核验：只读取回记录并检查当前文件，不回写库状态。
        self.archive_probe = ArchiveProbe(db, self.context.paths)
        self.task_reader = TaskReader(db)
        grant_service = self.context.get("grant_service")
        self.writer = LibraryWriter(db, entry, grant_service)
        # 批次 C：本地归档服务与批量归档任务 handler（文件副作用经 M5b，记录落隔离库）。
        self.archive_service = ArchiveService(db, entry, self.context.paths, grant_service)
        self.repo = TaskRepository(db)
        self.scheduler = TaskScheduler(self.repo, entry=entry)
        # D5 唯一可信任务提交入口：授权确认 → 绑定句柄落 context_json → 入队；
        # handler 经其重建持久化授权绑定。
        self.grant_tasks = GrantedTaskService(
            self.repo, grant_service, scheduler=self.scheduler
        )
        self.scheduler.register(
            "archive-books",
            build_archive_handler(self.archive_service, self.repo, self.grant_tasks),
        )

        # D7-IN-1：本地入库服务与 import-books handler 声明式接线。
        # 生产可信绑定受挂账①阻断：handler 在 grant_tasks 注入下 fail-closed；
        # 此处不提供 scheduler.submit 直提交入口，任务创建只能经 GrantedTaskService。
        ingest_guard = PathGuard([
            self.context.paths.library, self.context.paths.archive, self.context.paths.temp,
        ])
        self.ingest_service = IngestService(
            db, ingest_guard, self.context.paths, hash_service=HashService(),
        )
        self.scheduler.register(
            "import-books",
            build_import_handler(self.ingest_service, self.repo, grant_tasks=self.grant_tasks),
        )

        # 先创建主窗口并注册各类任务 handler，再启动调度器；避免启动后入队的
        # 任务找不到处理器。
        self.theme = ThemeController(self.app)
        self.theme.apply("light")
        self.window = MainWindow(
            self.library_reader, self.task_reader,
            writer=self.writer, repo=self.repo, scheduler=self.scheduler,
            grant_tasks=self.grant_tasks, history_reader=self.history_reader,
            archive_probe=self.archive_probe,
        )

        # 启动恢复：归位未完成任务（PENDING→QUEUED；RUNNING/CANCEL_REQUESTED→
        # INTERRUPTED 待核验，不自动重放）；再把 QUEUED 任务重新装入内存队列。
        self.recovery = TaskRecovery(self.repo)
        self.recovery.reconcile_on_start()
        self.scheduler.restore_pending()

        self.scheduler.start()

    def show(self) -> None:
        self.window.show()

    def exec(self) -> int:
        self.show()
        return self.app.exec()

    def close(self) -> None:
        if getattr(self, "scheduler", None) is not None:
            self.scheduler.stop()
        self.context.close()


def run(argv: Sequence[str] | None = None, *, seed: bool = False) -> int:
    """便捷启动入口；返回事件循环退出码。"""
    app = Ncm2Application(argv, seed=seed)
    try:
        return app.exec()
    finally:
        app.close()
