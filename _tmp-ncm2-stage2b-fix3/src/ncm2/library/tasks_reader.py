"""任务中心只读适配层。

批次 A 只复用 M6 ``TaskRepository`` 的查询能力，把 ORM 记录映射为
``TaskView`` 交给 UI；不在此重写任务调度器，也不暴露任何状态转换 / 执行入口。
"""

from __future__ import annotations

from ..db.database import Database
from ..tasks.repository import TaskRepository
from .models import TaskView


class TaskReader:
    """M6 任务中心只读查询适配。"""

    def __init__(self, db: Database) -> None:
        self._repo = TaskRepository(db)

    def list_tasks(
        self,
        *,
        status: str | None = None,
        task_type: str | None = None,
    ) -> list[TaskView]:
        records = self._repo.list(
            status=self._parse_status(status),
            task_type=task_type,
        )
        return [self._to_view(r) for r in records]

    def get(self, task_id: str) -> TaskView | None:
        try:
            record = self._repo.get(task_id)
        except Exception:
            return None
        return self._to_view(record)

    # ---- 内部 ----

    @staticmethod
    def _parse_status(status: str | None):
        if not status:
            return None
        from ..tasks.status import TaskStatus

        try:
            return TaskStatus(status)
        except ValueError:
            return None

    @staticmethod
    def _to_view(record) -> TaskView:
        return TaskView(
            task_id=record.task_id,
            name=record.name or "",
            task_type=record.task_type or "",
            status=record.status or "",
            source=record.source or "",
            priority=int(record.priority or 0),
            stage=record.stage or "",
            progress_done=int(record.progress_done or 0),
            progress_total=int(record.progress_total or 0),
            message=record.message or "",
            error_code=record.error_code or "",
            error_message=record.error_message or "",
            result_summary=record.result_summary or "",
            created_at=record.created_at,
            started_at=record.started_at,
            finished_at=record.finished_at,
        )
