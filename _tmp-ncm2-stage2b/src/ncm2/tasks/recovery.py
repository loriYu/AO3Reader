"""任务异常恢复（M6-4）。

应用异常退出 / 重启后的任务识别与恢复规则：

- **尚未执行**（PENDING / QUEUED）：未产生文件副作用，可重新入队；
- **执行中中断**（RUNNING）或退出时仍在取消请求（CANCEL_REQUESTED）：实际结果
  无法确认，转 ``INTERRUPTED`` 待核验，**不自动重放**；
- **已待核验 / 失败**（INTERRUPTED / FAILED / RECOVERING）：保持原状，列入待核验；
- **终态**（SUCCEEDED / CANCELLED）：不动。

安全口径：无法确认执行结果时不盲目重试；重新排队必须经显式核验后的
``requeue_for_review``，不做自动重放。恢复动作不绕过 M5b 许可机制（M6-5 接线）。
"""

from __future__ import annotations

from .errors import InvalidTransitionError
from .models import TaskRecord
from .repository import TaskRepository
from .status import TaskStatus

# 待核验 / 需人工介入状态：中断、失败、恢复中。
REVIEW_STATUSES: frozenset[TaskStatus] = frozenset(
    {TaskStatus.INTERRUPTED, TaskStatus.FAILED, TaskStatus.RECOVERING}
)


class TaskRecovery:
    """重启识别、中断保护与显式重试入口。"""

    def __init__(self, repo: TaskRepository) -> None:
        self._repo = repo

    def reconcile_on_start(self, *, requeue_pending: bool = True) -> dict[str, int]:
        """启动时扫描未完成任务，按上述规则归位。

        返回分类计数：requeued（重新入队）、interrupted（中断待核验）、
        reviewed（已在待核验态）、terminal（终态未动）。
        """
        counts = {"requeued": 0, "interrupted": 0, "reviewed": 0, "terminal": 0}

        for record in self._repo.list_active():
            cur = TaskStatus(record.status)

            if cur in (TaskStatus.PENDING, TaskStatus.QUEUED):
                if requeue_pending and cur is TaskStatus.PENDING:
                    self._repo.transition(
                        record.task_id, TaskStatus.QUEUED, message="重启后重新入队"
                    )
                counts["requeued"] += 1

            elif cur in (TaskStatus.RUNNING, TaskStatus.CANCEL_REQUESTED):
                # 执行结果无法确认：转 INTERRUPTED 待核验，不自动重放。
                self._repo.transition(
                    record.task_id,
                    TaskStatus.INTERRUPTED,
                    message="异常退出，执行结果待核验",
                )
                counts["interrupted"] += 1

            elif cur in REVIEW_STATUSES:
                counts["reviewed"] += 1

        return counts

    def list_needing_review(self) -> list[TaskRecord]:
        """待核验 / 需人工介入的任务（中断、失败、恢复中）。"""
        return [
            r for r in self._repo.list_active()
            if TaskStatus(r.status) in REVIEW_STATUSES
        ]

    def requeue_for_review(self, task_id: str) -> TaskRecord:
        """显式核验后重新排队：INTERRUPTED / FAILED / RECOVERING → QUEUED。

        不自动调用；只有人工确认未产生不可逆副作用后，才经此入口重试。
        """
        record = self._repo.get(task_id)
        cur = TaskStatus(record.status)

        if cur not in REVIEW_STATUSES:
            raise InvalidTransitionError(
                cur.value, TaskStatus.QUEUED.value, "仅待核验 / 失败 / 恢复中任务可重新排队"
            )

        if cur is not TaskStatus.RECOVERING:
            self._repo.transition(
                task_id, TaskStatus.RECOVERING, message="核验后进入恢复"
            )
        return self._repo.transition(
            task_id, TaskStatus.QUEUED, message="核验通过，重新排队"
        )
