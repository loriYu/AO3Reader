"""任务仓储（M6-1）。

任务登记与实际执行分离：仓储负责任务记录、状态转换与事件 / 日志 / 结果落库；
调度与执行在 M6-2。业务模块只能经仓储接口改任务状态，不得直接改写任务库表字段。

线程 / 进程边界：本仓储基于隔离 SQLite 与会话上下文；跨进程并发写库的序列化、
分布式调度归后续专题。
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.database import Database
from .errors import (
    GrantRefConflictError,
    InvalidTransitionError,
    TaskNotFoundError,
    TerminalTaskError,
)
from .models import TaskEvent, TaskLog, TaskRecord, TaskResult
from .status import TaskStatus, can_transition, is_terminal

# 未完成 / 待恢复状态集合：重复防护与同类互斥按此判定（排除已落定终态）。
ACTIVE_STATUSES: frozenset[TaskStatus] = frozenset(
    {
        TaskStatus.PENDING,
        TaskStatus.QUEUED,
        TaskStatus.RUNNING,
        TaskStatus.CANCEL_REQUESTED,
        TaskStatus.RECOVERING,
        TaskStatus.INTERRUPTED,
    }
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _dumps(value: Any) -> str:
    return json.dumps(value or {}, ensure_ascii=False)


def _load(text: str) -> dict[str, Any]:
    try:
        return json.loads(text) if text else {}
    except json.JSONDecodeError:
        return {}


class TaskRepository:
    """任务记录、状态机转换与结果 / 日志落库入口。"""

    def __init__(self, db: Database) -> None:
        self._db = db

    # ---- 查询 ----

    def get(self, task_id: str) -> TaskRecord:
        with self._db.session() as s:
            record = s.get(TaskRecord, task_id)
            if record is None:
                raise TaskNotFoundError(task_id)
            return record

    def list(self, *, status: TaskStatus | None = None,
             task_type: str | None = None) -> list[TaskRecord]:
        stmt = select(TaskRecord)
        if status is not None:
            stmt = stmt.where(TaskRecord.status == status.value)
        if task_type is not None:
            stmt = stmt.where(TaskRecord.task_type == task_type)
        stmt = stmt.order_by(TaskRecord.created_at)
        with self._db.session() as s:
            return list(s.scalars(stmt).all())

    def list_active(self) -> list[TaskRecord]:
        """未完成 / 待恢复状态任务（重复防护、互斥判定依据）。"""
        values = [s.value for s in ACTIVE_STATUSES]
        stmt = select(TaskRecord).where(TaskRecord.status.in_(values))
        stmt = stmt.order_by(TaskRecord.created_at)
        with self._db.session() as s:
            return list(s.scalars(stmt).all())

    def find_active_by_fingerprint(self, fingerprint: str) -> TaskRecord | None:
        if not fingerprint:
            return None
        stmt = select(TaskRecord).where(TaskRecord.fingerprint == fingerprint)
        stmt = stmt.where(TaskRecord.status.in_([s.value for s in ACTIVE_STATUSES]))
        with self._db.session() as s:
            return s.scalars(stmt).first()

    # ---- 登记 ----

    def create(
        self,
        *,
        task_type: str,
        name: str,
        description: str = "",
        priority: int = 0,
        source: str = "manual",
        params: dict[str, Any] | None = None,
        context: dict[str, Any] | None = None,
        fingerprint: str = "",
    ) -> TaskRecord:
        """登记一个 PENDING 任务；不触发执行。"""
        task_id = uuid.uuid4().hex
        now = _utcnow()
        record = TaskRecord(
            task_id=task_id,
            task_type=task_type,
            name=name,
            description=description,
            priority=priority,
            source=source,
            status=TaskStatus.PENDING.value,
            fingerprint=fingerprint,
            params_json=_dumps(params),
            context_json=_dumps(context),
            created_at=now,
        )
        event = TaskEvent(
            event_id=uuid.uuid4().hex,
            task_id=task_id,
            from_status=None,
            to_status=TaskStatus.PENDING.value,
            event_type="created",
            message="任务登记",
            created_at=now,
        )
        with self._db.session() as s:
            s.add(record)
            s.flush()  # 先落主表，保证事件外键可引用任务行
            s.add(event)
            return record

    # ---- 状态机 ----

    def transition(
        self,
        task_id: str,
        to_status: TaskStatus,
        *,
        message: str = "",
    ) -> TaskRecord:
        """按状态机合法转换任务；非法转换 / 终态重入拒绝。"""
        with self._db.session() as s:
            record = s.get(TaskRecord, task_id)
            if record is None:
                raise TaskNotFoundError(task_id)

            cur = TaskStatus(record.status)
            if is_terminal(cur):
                raise TerminalTaskError(
                    f"任务 {task_id} 已处于终态 {cur.value}，不可继续执行"
                )
            if not can_transition(cur, to_status):
                raise InvalidTransitionError(
                    cur.value, to_status.value, "不在状态机允许集合内"
                )

            now = _utcnow()
            record.status = to_status.value
            if message:
                record.message = message

            # 时间戳：进入执行段记 started_at；落定终态记 finished_at。
            if to_status is TaskStatus.RUNNING and record.started_at is None:
                record.started_at = now
            if to_status in (TaskStatus.SUCCEEDED, TaskStatus.CANCELLED):
                record.finished_at = now
            # FAILED / INTERRUPTED 未落定：不记 finished_at，留待恢复判定。

            event = TaskEvent(
                event_id=uuid.uuid4().hex,
                task_id=task_id,
                from_status=cur.value,
                to_status=to_status.value,
                event_type="status_change",
                message=message,
                created_at=now,
            )
            s.add(event)
            return record

    # ---- 授权句柄绑定（D5 唯一可信入口调用）----

    def attach_grant_ref(self, task_id: str, grant_id: str) -> TaskRecord:
        """把授权句柄 ``grant_id`` 写入任务 ``context_json``。

        仅由任务提交入口在授权记录 ``confirm`` 成功后调用；任务已存在授权句柄
        时拒绝覆盖，防止业务调用方在任务落库后替换 / 伪造授权上下文。
        """
        grant_id = (grant_id or "").strip()
        if not grant_id:
            raise ValueError("grant_id 不能为空")
        with self._db.session() as s:
            record = s.get(TaskRecord, task_id)
            if record is None:
                raise TaskNotFoundError(task_id)
            ctx = _load(record.context_json)
            if ctx.get("grant_id"):
                raise GrantRefConflictError(
                    f"任务 {task_id} 已绑定授权句柄 {ctx['grant_id']}，禁止替换"
                )
            ctx["grant_id"] = grant_id
            record.context_json = _dumps(ctx)
            return record

    # ---- 结果 / 日志 ----

    def finalize(
        self,
        task_id: str,
        to_status: TaskStatus,
        outcome: str,
        summary: str = "",
        detail: dict[str, Any] | None = None,
    ) -> TaskRecord:
        """同事务落定终态并登记结果：状态与结果同时可见，避免先落状态后写结果的竞态。"""
        now = _utcnow()
        with self._db.session() as s:
            record = s.get(TaskRecord, task_id)
            if record is None:
                raise TaskNotFoundError(task_id)
            cur = TaskStatus(record.status)
            if is_terminal(cur):
                raise TerminalTaskError(
                    f"任务 {task_id} 已处于终态 {cur.value}，不可继续执行"
                )
            if not can_transition(cur, to_status):
                raise InvalidTransitionError(
                    cur.value, to_status.value, "不在状态机允许集合内"
                )

            record.status = to_status.value
            if summary:
                record.message = summary
            if to_status in (TaskStatus.SUCCEEDED, TaskStatus.CANCELLED):
                record.finished_at = now

            s.add(TaskEvent(
                event_id=uuid.uuid4().hex,
                task_id=task_id,
                from_status=cur.value,
                to_status=to_status.value,
                event_type="status_change",
                message=summary,
                created_at=now,
            ))

            existing = s.scalars(
                select(TaskResult).where(TaskResult.task_id == task_id)
            ).first()
            if existing is not None:
                existing.outcome = outcome
                existing.summary = summary
                existing.detail_json = _dumps(detail)
                existing.finished_at = record.finished_at or now
            else:
                s.add(TaskResult(
                    result_id=uuid.uuid4().hex,
                    task_id=task_id,
                    outcome=outcome,
                    summary=summary,
                    detail_json=_dumps(detail),
                    finished_at=record.finished_at or now,
                ))
            return record

    def record_result(
        self,
        task_id: str,
        outcome: str,
        summary: str = "",
        detail: dict[str, Any] | None = None,
    ) -> TaskResult:
        """登记终态结果 / 摘要（一任务一结果，重复登记覆盖）。"""
        now = _utcnow()
        with self._db.session() as s:
            record = s.get(TaskRecord, task_id)
            if record is None:
                raise TaskNotFoundError(task_id)
            existing = s.scalars(
                select(TaskResult).where(TaskResult.task_id == task_id)
            ).first()
            if existing is not None:
                existing.outcome = outcome
                existing.summary = summary
                existing.detail_json = _dumps(detail)
                existing.finished_at = record.finished_at or now
                return existing
            result = TaskResult(
                result_id=uuid.uuid4().hex,
                task_id=task_id,
                outcome=outcome,
                summary=summary,
                detail_json=_dumps(detail),
                finished_at=record.finished_at or now,
            )
            s.add(result)
            return result

    def add_log(
        self,
        task_id: str,
        level: str = "info",
        stage: str = "",
        message: str = "",
    ) -> TaskLog:
        """写一条分阶段执行日志。"""
        with self._db.session() as s:
            record = s.get(TaskRecord, task_id)
            if record is None:
                raise TaskNotFoundError(task_id)
            log = TaskLog(
                log_id=uuid.uuid4().hex,
                task_id=task_id,
                level=level,
                stage=stage,
                message=message,
                created_at=_utcnow(),
            )
            s.add(log)
            return log

    # ---- 进度 / 错误 / 快照（M6-3）----

    def update_progress(
        self,
        task_id: str,
        *,
        stage: str | None = None,
        done: int | None = None,
        total: int | None = None,
        message: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
        log_level: str | None = None,
        log_message: str | None = None,
    ) -> TaskRecord:
        """统一进度 / 阶段 / 说明 / 错误登记接口；业务不得直改库表字段。

        终态任务拒绝更新；进度计数非负且 done ≤ total。
        """
        if done is not None and done < 0:
            raise ValueError("progress_done 不能为负")
        if total is not None and total < 0:
            raise ValueError("progress_total 不能为负")
        if done is not None and total is not None and done > total:
            raise ValueError("progress_done 不能大于 progress_total")

        with self._db.session() as s:
            record = s.get(TaskRecord, task_id)
            if record is None:
                raise TaskNotFoundError(task_id)
            if is_terminal(TaskStatus(record.status)):
                raise TerminalTaskError(
                    f"任务 {task_id} 已处于终态，不可更新进度"
                )

            if stage is not None:
                record.stage = stage
            if done is not None:
                record.progress_done = done
            if total is not None:
                record.progress_total = total
            if message is not None:
                record.message = message
            if error_code is not None:
                record.error_code = error_code
            if error_message is not None:
                record.error_message = error_message

            if log_message is not None:
                s.add(TaskLog(
                    log_id=uuid.uuid4().hex,
                    task_id=task_id,
                    level=log_level or "info",
                    stage=record.stage,
                    message=log_message,
                    created_at=_utcnow(),
                ))
            return record

    def record_failure(
        self,
        task_id: str,
        code: str,
        message: str,
        detail: dict[str, Any] | None = None,
    ) -> TaskResult:
        """统一失败登记：错误码 / 错误信息落主表，结果落 FAILED。"""
        now = _utcnow()
        with self._db.session() as s:
            record = s.get(TaskRecord, task_id)
            if record is None:
                raise TaskNotFoundError(task_id)
            cur = TaskStatus(record.status)
            if not is_terminal(cur):
                record.error_code = code
                record.error_message = message
                if cur is not TaskStatus.FAILED:
                    record.status = TaskStatus.FAILED.value

            existing = s.scalars(
                select(TaskResult).where(TaskResult.task_id == task_id)
            ).first()
            detail_payload = {"code": code, **(detail or {})}
            if existing is not None:
                existing.outcome = "failed"
                existing.summary = message
                existing.detail_json = _dumps(detail_payload)
                existing.finished_at = record.finished_at or now
                return existing
            result = TaskResult(
                result_id=uuid.uuid4().hex,
                task_id=task_id,
                outcome="failed",
                summary=message,
                detail_json=_dumps(detail_payload),
                finished_at=record.finished_at or now,
            )
            s.add(result)
            return result

    def progress_snapshot(self, task_id: str) -> dict[str, Any]:
        """读取任务进度快照（阶段 / 进度 / 说明 / 错误 / 摘要）。"""
        record = self.get(task_id)
        result = self.result(task_id)
        return {
            "task_id": record.task_id,
            "status": record.status,
            "stage": record.stage,
            "progress_done": record.progress_done,
            "progress_total": record.progress_total,
            "message": record.message,
            "error_code": record.error_code,
            "error_message": record.error_message,
            "result_summary": result.summary if result else record.result_summary,
            "outcome": result.outcome if result else None,
        }

    # ---- 取值辅助 ----

    @staticmethod
    def params(record: TaskRecord) -> dict[str, Any]:
        return _load(record.params_json)

    @staticmethod
    def context(record: TaskRecord) -> dict[str, Any]:
        return _load(record.context_json)

    def bump_attempts(self, task_id: str) -> int:
        """进入执行前把该任务尝试次数 +1，返回更新后的次数；记录不存在抛 ``TaskNotFoundError``。"""
        with self._db.session() as s:
            record = s.get(TaskRecord, task_id)
            if record is None:
                raise TaskNotFoundError(task_id)
            record.attempts = int(record.attempts or 0) + 1
            return record.attempts

    def events(self, task_id: str) -> list[TaskEvent]:
        with self._db.session() as s:
            return list(
                s.scalars(
                    select(TaskEvent)
                    .where(TaskEvent.task_id == task_id)
                    .order_by(TaskEvent.created_at)
                ).all()
            )

    def logs(self, task_id: str) -> list[TaskLog]:
        with self._db.session() as s:
            return list(
                s.scalars(
                    select(TaskLog)
                    .where(TaskLog.task_id == task_id)
                    .order_by(TaskLog.created_at)
                ).all()
            )

    def result(self, task_id: str) -> TaskResult | None:
        with self._db.session() as s:
            return s.scalars(
                select(TaskResult).where(TaskResult.task_id == task_id)
            ).first()

    # ---- 记录清理（B2-a：仅删除任务记录，不动书库 / 磁盘文件）----

    @staticmethod
    def is_active_record(record: TaskRecord) -> bool:
        """是否处于未完成 / 待恢复状态（这类记录不允许被清理删除）。"""
        try:
            status = TaskStatus(record.status)
        except ValueError:
            return True
        return status in ACTIVE_STATUSES

    def delete_record(self, task_id: str) -> None:
        """删除一条已结束任务的记录及其事件 / 日志 / 结果（不触碰任何书库文件）。

        正在未完成 / 待恢复状态的任务拒绝删除；记录不存在抛 ``TaskNotFoundError``。
        """
        with self._db.session() as s:
            record = s.get(TaskRecord, task_id)
            if record is None:
                raise TaskNotFoundError(task_id)
            if self.is_active_record(record):
                raise InvalidTransitionError(
                    TaskStatus(record.status), TaskStatus(record.status),
                    f"任务 {task_id} 尚未结束，不得清理记录",
                )
            self._delete_children(s, task_id)
            s.delete(record)

    def clear_finished(self) -> int:
        """清理全部已结束任务记录；返回清理条数。未完成 / 待恢复记录保留。"""
        with self._db.session() as s:
            records = list(s.scalars(select(TaskRecord)).all())
            finished = [r for r in records if not self.is_active_record(r)]
            for record in finished:
                self._delete_children(s, record.task_id)
                s.delete(record)
            return len(finished)

    # ---- 内部 ----

    @staticmethod
    def _delete_children(s: Session, task_id: str) -> None:
        for child in (TaskEvent, TaskLog, TaskResult):
            for row in s.scalars(select(child).where(child.task_id == task_id)).all():
                s.delete(row)
        # 先把子表删除落盘，再删主表，避免外键约束在主表 DELETE 时仍命中子行。
        s.flush()

    def session(self) -> Iterator[Session]:
        """暴露底层会话上下文（供调度层在同一事务内复合操作；M6-2 使用）。"""
        yield from self._db.session()
