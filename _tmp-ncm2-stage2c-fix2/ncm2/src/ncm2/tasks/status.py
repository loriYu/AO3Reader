"""任务状态机（M6-1）。

九态定义与合法转换规则集中在此，任务中心其余代码不直接拼装状态、不绕过
转换表。状态转换条件不可随意修改；终态任务不得重新执行。

状态口径（M6 指令）：

- PENDING：等待执行；
- QUEUED：已进入执行队列；
- RUNNING：正在执行；
- SUCCEEDED：执行成功（终态，不可重入）；
- FAILED：执行失败；
- CANCEL_REQUESTED：已请求取消（请求不等于已取消）；
- CANCELLED：已取消（终态，不得意外继续）；
- RECOVERING：正在恢复；
- INTERRUPTED：异常中断。

取消链路：收到取消请求先进入 ``CANCEL_REQUESTED``，只有确认未产生副作用后才
转入 ``CANCELLED``；执行中收到取消请求的任务，收尾阶段允许落定到 SUCCEEDED /
FAILED / INTERRUPTED。
"""

from __future__ import annotations

import enum


class TaskStatus(str, enum.Enum):
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCEL_REQUESTED = "cancel_requested"
    CANCELLED = "cancelled"
    RECOVERING = "recovering"
    INTERRUPTED = "interrupted"


# 终态：任务落定后不得重新启动或继续执行。
TERMINAL_STATUSES: frozenset[TaskStatus] = frozenset(
    {TaskStatus.SUCCEEDED, TaskStatus.CANCELLED}
)

# 合法转换表：src -> 允许的目标状态集合。
_ALLOWED: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.PENDING: frozenset(
        {TaskStatus.QUEUED, TaskStatus.CANCEL_REQUESTED, TaskStatus.INTERRUPTED}
    ),
    TaskStatus.QUEUED: frozenset(
        {
            TaskStatus.RUNNING,
            TaskStatus.CANCEL_REQUESTED,
            TaskStatus.INTERRUPTED,
        }
    ),
    TaskStatus.RUNNING: frozenset(
        {
            TaskStatus.SUCCEEDED,
            TaskStatus.FAILED,
            TaskStatus.CANCEL_REQUESTED,
            TaskStatus.INTERRUPTED,
        }
    ),
    TaskStatus.CANCEL_REQUESTED: frozenset(
        {
            TaskStatus.CANCELLED,
            TaskStatus.RUNNING,
            TaskStatus.SUCCEEDED,
            TaskStatus.FAILED,
            TaskStatus.INTERRUPTED,
        }
    ),
    TaskStatus.INTERRUPTED: frozenset({TaskStatus.RECOVERING}),
    TaskStatus.FAILED: frozenset({TaskStatus.RECOVERING}),
    TaskStatus.RECOVERING: frozenset(
        {
            TaskStatus.SUCCEEDED,
            TaskStatus.FAILED,
            TaskStatus.CANCELLED,
            TaskStatus.INTERRUPTED,
            TaskStatus.QUEUED,
        }
    ),
    TaskStatus.SUCCEEDED: frozenset(),
    TaskStatus.CANCELLED: frozenset(),
}


def is_terminal(status: TaskStatus) -> bool:
    """是否终态（不可重入、不可继续执行）。"""
    return status in TERMINAL_STATUSES


def can_transition(src: TaskStatus, dst: TaskStatus) -> bool:
    """从 ``src`` 到 ``dst`` 是否为合法转换；同态视为不转换（拒绝）。"""
    if src is dst:
        return False
    return dst in _ALLOWED.get(src, frozenset())
