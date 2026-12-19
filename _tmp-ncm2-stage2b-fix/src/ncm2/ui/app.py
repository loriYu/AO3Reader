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
from ..library.reader import LibraryReader
from ..library.seed import seed_sample
from ..library.tasks_reader import TaskReader
from ..library.writer import LibraryWriter
from ..tasks import TaskRepository, TaskScheduler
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
        self.app = QApplication(list(argv) if argv is not None else sys.argv)
        self.context = context or AppContext()

        db = self.context.attach_database()
        self.context.attach_protected_entry(db)
        entry = self.context.get("entry")

        if seed:
            seed_sample(db)

        self.library_reader = LibraryReader(db)
        self.task_reader = TaskReader(db)
        self.writer = LibraryWriter(db, entry)
        self.repo = TaskRepository(db)
        self.scheduler = TaskScheduler(self.repo, entry=entry)
        self.scheduler.start()

        self.theme = ThemeController(self.app)
        self.theme.apply("light")

        self.window = MainWindow(
            self.library_reader, self.task_reader,
            writer=self.writer, repo=self.repo, scheduler=self.scheduler,
        )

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
