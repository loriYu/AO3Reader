"""任务中心域异常（M6-1）。"""

from __future__ import annotations


class TaskError(Exception):
    """任务中心域异常基类。"""


class TaskNotFoundError(TaskError):
    """任务不存在。"""


class InvalidTransitionError(TaskError):
    """非法状态转换：不在状态机允许集合内，或终态被重入。"""

    def __init__(self, from_status: str, to_status: str, reason: str) -> None:
        super().__init__(f"非法状态转换 {from_status} -> {to_status}: {reason}")
        self.from_status = from_status
        self.to_status = to_status
        self.reason = reason


class TerminalTaskError(TaskError):
    """终态任务被要求重新启动 / 继续执行 / 再次转换。"""


class GrantRefConflictError(TaskError):
    """任务授权句柄（grant_id）已绑定，禁止覆盖 / 替换。"""
