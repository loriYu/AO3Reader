"""任务中心 ORM 模型（M6-1）。

表划分：
- ``tasks``：任务主表，登记身份、类型、优先级、来源、状态、参数与执行上下文；
- ``task_events``：状态变化与关键事件记录；
- ``task_logs``：分阶段执行日志；
- ``task_results``：任务终态结果 / 摘要（一任务一结果）。

口径：
- 任务参数、结果明细以 JSON 文本落库；不把大段文件内容写入任务表；
- 敏感凭据 / 密钥不得作为任务参数落库；本批不引入加密，敏感字段应在传入前剔除
  或脱敏（跨进程凭据加密归 08 专题）；
- 状态变化与关键事件经仓储事务写入，保证主表与事件记录一致。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..db.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TaskRecord(Base):
    """任务主表记录。"""

    __tablename__ = "tasks"

    task_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_type: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    # 数字越小优先级越高（沿用任务优先级约定）。
    priority: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(64), default="manual")
    status: Mapped[str] = mapped_column(String(32), index=True)
    fingerprint: Mapped[str] = mapped_column(String(64), default="", index=True)
    params_json: Mapped[str] = mapped_column(Text, default="{}")
    context_json: Mapped[str] = mapped_column(Text, default="{}")

    # 进度 / 执行说明（M6-3 细化，M6-1 预留字段）。
    stage: Mapped[str] = mapped_column(String(64), default="")
    progress_done: Mapped[int] = mapped_column(Integer, default=0)
    progress_total: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str] = mapped_column(Text, default="")
    error_code: Mapped[str] = mapped_column(String(64), default="")
    error_message: Mapped[str] = mapped_column(Text, default="")
    result_summary: Mapped[str] = mapped_column(Text, default="")
    # 恢复口径：fresh / interrupted / succeeded / unverified（M6-4 落地）。
    recovery_state: Mapped[str] = mapped_column(String(32), default="fresh")
    # 执行尝试次数：每次进入 RUNNING 执行前 +1（对齐 NCM1 core/tasks.py 口径）。
    attempts: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class TaskEvent(Base):
    """任务状态变化 / 关键事件记录。"""

    __tablename__ = "task_events"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.task_id"), index=True)
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str] = mapped_column(String(32))
    event_type: Mapped[str] = mapped_column(String(32), default="status_change")
    message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class TaskLog(Base):
    """分阶段执行日志。"""

    __tablename__ = "task_logs"

    log_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.task_id"), index=True)
    level: Mapped[str] = mapped_column(String(16), default="info")
    stage: Mapped[str] = mapped_column(String(64), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class TaskResult(Base):
    """任务终态结果 / 摘要（一任务一条）。"""

    __tablename__ = "task_results"
    __table_args__ = (UniqueConstraint("task_id", name="uq_task_result_task"),)

    result_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.task_id"))
    outcome: Mapped[str] = mapped_column(String(16), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    detail_json: Mapped[str] = mapped_column(Text, default="{}")
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
