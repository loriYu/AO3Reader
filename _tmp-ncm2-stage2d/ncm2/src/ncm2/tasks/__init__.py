"""任务中心（M6）：统一任务登记、状态机、调度、进度日志与恢复。

M6-1 落地：任务实体、九态状态机、持久化与基础仓储；M6-2 落地进程内调度器；
进度日志细化、异常恢复与安全入口集成按后续子阶段交付。
"""

from .errors import (
    GrantRefConflictError,
    InvalidTransitionError,
    TaskError,
    TaskNotFoundError,
    TerminalTaskError,
)
from .grant_task_service import GrantTaskError, GrantedTaskService
from .mode_switch import (
    ModeSwitchService,
    SwitchReport,
    TaskClassification,
    HandlingResult,
    BUCKET_RUNNING_CLOUD,
    BUCKET_QUEUED_CLOUD,
    BUCKET_ISSUED_EXCEPTION,
    BUCKET_LOCAL,
    BUCKET_TERMINAL,
    HANDLE_STOP_CHECKPOINT,
    HANDLE_DEQUEUE_REVIEW,
    HANDLE_INVALIDATE_GRANT,
    HANDLE_CONTINUE,
    HANDLE_KEEP_SCOPE,
    HANDLE_TERMINAL,
)
from .recovery import TaskRecovery, REVIEW_STATUSES
from .recovery_recheck import (
    RecoveryRecheckService,
    RecoveryReport,
    RecoveryEntry,
    TRACE_NONE,
    TRACE_SUCCESS,
    TRACE_UNCERTAIN,
    RECHECK_REENTER,
    RECHECK_SUCCESS,
    RECHECK_UNCERTAIN,
)
from .repository import TaskRepository, ACTIVE_STATUSES
from .scheduler import TaskScheduler
from .status import TaskStatus
from .action_service import TaskActionService, TaskActionDeniedError

__all__ = [
    "TaskRepository",
    "TaskScheduler",
    "TaskActionService",
    "TaskActionDeniedError",
    "TaskRecovery",
    "TaskStatus",
    "ACTIVE_STATUSES",
    "REVIEW_STATUSES",
    "GrantedTaskService",
    "GrantTaskError",
    "GrantRefConflictError",
    "TaskError",
    "TaskNotFoundError",
    "InvalidTransitionError",
    "TerminalTaskError",
    "ModeSwitchService",
    "SwitchReport",
    "TaskClassification",
    "HandlingResult",
    "BUCKET_RUNNING_CLOUD",
    "BUCKET_QUEUED_CLOUD",
    "BUCKET_ISSUED_EXCEPTION",
    "BUCKET_LOCAL",
    "BUCKET_TERMINAL",
    "HANDLE_STOP_CHECKPOINT",
    "HANDLE_DEQUEUE_REVIEW",
    "HANDLE_INVALIDATE_GRANT",
    "HANDLE_CONTINUE",
    "HANDLE_KEEP_SCOPE",
    "HANDLE_TERMINAL",
    "RecoveryRecheckService",
    "RecoveryReport",
    "RecoveryEntry",
    "TRACE_NONE",
    "TRACE_SUCCESS",
    "TRACE_UNCERTAIN",
    "RECHECK_REENTER",
    "RECHECK_SUCCESS",
    "RECHECK_UNCERTAIN",
]
