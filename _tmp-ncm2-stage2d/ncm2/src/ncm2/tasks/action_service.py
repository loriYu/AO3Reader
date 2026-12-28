"""任务中心本地动作编排（B2-a）。

职责边界（对齐 NCM1 ``TasksPage`` 的本地动作，不引入云端 / 删除书库能力）：

- 取消排队 / 进行中任务；失败任务重新入队；查看任务详情；清理已结束任务记录；
- 所有写侧动作（取消请求、重试入队、清理记录）必须经既有审计门禁：审计服务
  未装配、意图未持久化、STARTED 未持久化时，在任何副作用之前 fail-closed；
- 重试只允许从 ``FAILED`` 发起：``SUCCEEDED`` 已提交成功副作用，不得重复执行；
  重试以原任务类型 / 参数 / 上下文登记一条新任务记录，旧失败记录保留为历史，
  不覆盖、不复活；
- 清理记录只删除任务主表及其事件 / 日志 / 结果，不删除书籍、正文文件或归档；
- 详情为只读；消息 / 错误经既有脱敏口径输出。

不做：云端任务重试 / 取消、压缩包密码续跑、记录之外的任何书库写操作。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from ..security.audit_service import redact
from ..security.result import Outcome
from .errors import InvalidTransitionError, TaskNotFoundError
from .repository import TaskRepository
from .scheduler import TaskScheduler
from .status import TaskStatus


class TaskActionDeniedError(RuntimeError):
    """任务动作被安全门禁阻断（审计不可用 / 状态不允许 / 要素不符）。"""


class TaskActionService:
    """任务中心本地动作编排，仓储 + 调度器 + 审计的薄编排层。"""

    def __init__(
        self,
        repo: TaskRepository,
        scheduler: TaskScheduler,
        *,
        audit: Any = None,
    ) -> None:
        self._repo = repo
        self._scheduler = scheduler
        self._audit = audit

    # ------------------------------------------------------------------
    # 取消
    # ------------------------------------------------------------------

    def cancel(self, task_id: str, *, actor: str = "local") -> dict[str, Any]:
        """请求取消一条未结束任务；先置 ``CANCEL_REQUESTED``，不等于已取消。"""
        record = self._require_record(task_id)
        status = TaskStatus(record.status)
        if status not in (TaskStatus.PENDING, TaskStatus.QUEUED, TaskStatus.RUNNING):
            raise TaskActionDeniedError(
                f"任务 {task_id} 当前状态 {status.value} 不可取消"
            )

        intent_id = self._open_intent(
            action="task_cancel", category="LOCAL", subject=task_id,
            detail={"op": "cancel", "task_type": record.task_type},
        )
        try:
            self._scheduler.request_cancel(task_id)
        except Exception:
            self._close_intent(intent_id, Outcome.FAILED, reason="取消请求落库失败")
            raise
        self._close_intent(intent_id, Outcome.SUCCESS, reason="取消请求已登记")
        return {"task_id": task_id, "ok": True, "status": TaskStatus.CANCEL_REQUESTED.value}

    # ------------------------------------------------------------------
    # 重试（仅 FAILED）
    # ------------------------------------------------------------------

    def retry_failed(self, task_id: str, *, actor: str = "local") -> dict[str, Any]:
        """把一条 FAILED 任务以原参数登记为新任务并入队。

        - 仅 ``FAILED`` 可重试；``SUCCEEDED`` 已提交成功副作用，拒绝重复执行；
          ``CANCELLED`` / ``INTERRUPTED`` 等走既有恢复核验路径，不在此直接重放；
        - 旧失败记录保留为历史；新任务复用原 ``params`` / ``context``，不继承
          旧授权句柄（旧授权不可用于新任务）。
        """
        record = self._require_record(task_id)
        status = TaskStatus(record.status)
        if status is not TaskStatus.FAILED:
            raise TaskActionDeniedError(
                f"任务 {task_id} 状态为 {status.value}，仅失败任务可重试"
            )

        params = self._repo.params(record)
        context = dict(self._repo.context(record))
        # 不把旧任务授权句柄带到新任务；新任务按其自身链路重新核验。
        context.pop("grant_id", None)

        intent_id = self._open_intent(
            action="task_retry", category="LOCAL", subject=task_id,
            detail={"op": "retry", "task_type": record.task_type},
        )
        try:
            new_record = self._scheduler.submit(
                task_type=record.task_type,
                name=record.name,
                description=record.description,
                priority=record.priority,
                source="retry",
                params=params,
                context=context,
            )
        except Exception:
            self._close_intent(intent_id, Outcome.FAILED, reason="重试入队失败")
            raise
        self._close_intent(
            intent_id, Outcome.SUCCESS,
            reason=f"已登记重试任务 {new_record.task_id}",
        )
        return {
            "task_id": task_id,
            "ok": True,
            "new_task_id": new_record.task_id,
            "status": new_record.status,
        }

    # ------------------------------------------------------------------
    # 清理已结束记录
    # ------------------------------------------------------------------

    def clear_finished(self, *, actor: str = "local") -> dict[str, Any]:
        """清理全部已结束任务记录；未完成 / 待恢复记录保留。不触碰书库文件。"""
        intent_id = self._open_intent(
            action="task_clear_finished", category="LOCAL", subject="",
            detail={"op": "clear_finished"},
        )
        try:
            count = self._repo.clear_finished()
        except Exception:
            self._close_intent(intent_id, Outcome.FAILED, reason="清理记录失败")
            raise
        self._close_intent(
            intent_id, Outcome.SUCCESS, reason=f"已清理 {count} 条结束任务记录",
        )
        return {"ok": True, "removed": count}

    def delete_record(self, task_id: str, *, actor: str = "local") -> dict[str, Any]:
        """删除单条已结束任务记录；未结束任务拒绝。不触碰书库文件。"""
        record = self._require_record(task_id)
        if self._repo.is_active_record(record):
            raise TaskActionDeniedError(f"任务 {task_id} 尚未结束，不得清理")

        intent_id = self._open_intent(
            action="task_delete_record", category="LOCAL", subject=task_id,
            detail={"op": "delete_record", "task_type": record.task_type},
        )
        try:
            self._repo.delete_record(task_id)
        except Exception:
            self._close_intent(intent_id, Outcome.FAILED, reason="删除记录失败")
            raise
        self._close_intent(intent_id, Outcome.SUCCESS, reason="任务记录已清理")
        return {"task_id": task_id, "ok": True}

    # ------------------------------------------------------------------
    # 详情（只读）
    # ------------------------------------------------------------------

    def detail(self, task_id: str) -> dict[str, Any]:
        """只读组装任务详情：主记录 + 终态结果 + 事件 + 日志（消息 / 错误脱敏）。"""
        record = self._require_record(task_id)
        result = self._repo.result(task_id)
        events = [
            {
                "from_status": e.from_status or "",
                "to_status": e.to_status or "",
                "event_type": e.event_type or "",
                "message": redact(e.message),
                "created_at": e.created_at,
            }
            for e in self._repo.events(task_id)
        ]
        logs = [
            {
                "level": l.level or "",
                "stage": l.stage or "",
                "message": redact(l.message),
                "created_at": l.created_at,
            }
            for l in self._repo.logs(task_id)
        ]
        detail: dict[str, Any] = {
            "task_id": record.task_id,
            "name": record.name or "",
            "task_type": record.task_type or "",
            "status": record.status or "",
            "source": record.source or "",
            "stage": record.stage or "",
            "progress_done": int(record.progress_done or 0),
            "progress_total": int(record.progress_total or 0),
            "attempts": int(record.attempts or 0),
            "message": redact(record.message),
            "error_code": record.error_code or "",
            "error_message": redact(record.error_message),
            "created_at": record.created_at,
            "started_at": record.started_at,
            "finished_at": record.finished_at,
            "events": events,
            "logs": logs,
        }
        if result is not None:
            detail["result"] = {
                "outcome": result.outcome or "",
                "summary": redact(result.summary),
                "detail": self._redact_node(self._safe_detail(result.detail_json)),
                "finished_at": result.finished_at,
            }
        return detail

    # ------------------------------------------------------------------
    # 审计门禁
    # ------------------------------------------------------------------

    def _open_intent(
        self, *, action: str, category: str, subject: str, detail: dict[str, Any],
    ) -> str:
        if self._audit is None:
            raise TaskActionDeniedError("审计服务未装配，fail-closed，阻断任务动作")
        handle = self._audit.begin_intent(
            task_id=None, source="local", action=action, category=category,
            object_summary=subject, detail=detail,
        )
        if not getattr(handle, "persisted", False):
            raise TaskActionDeniedError("执行前审计意图未可靠持久化，阻断副作用")
        if not self._audit.mark_started(handle.intent_id):
            raise TaskActionDeniedError("动作启动资格未可靠持久化（STARTED），阻断副作用")
        return handle.intent_id

    def _close_intent(self, intent_id: str, outcome: Outcome, *, reason: str) -> str:
        if self._audit is None or not intent_id:
            return "missing"
        try:
            return self._audit.complete_intent(intent_id, outcome, reason=reason)
        except Exception:  # noqa: BLE001 - 闭环异常不掩盖业务结果
            return "pending_repair"

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------

    def _require_record(self, task_id: str):
        if not task_id:
            raise ValueError("任务标识不得为空")
        try:
            return self._repo.get(task_id)
        except TaskNotFoundError:
            raise
        except InvalidTransitionError:
            raise

    @staticmethod
    def _safe_detail(text: str) -> dict[str, Any]:
        import json

        try:
            value = json.loads(text) if text else {}
        except json.JSONDecodeError:
            return {}
        return value if isinstance(value, dict) else {}

    @staticmethod
    def _redact_node(value: Any) -> Any:
        """递归对结果明细里的字符串叶子做凭据 / 令牌 / 邮箱脱敏，保留字典 / 列表结构。

        只变换交付给界面的副本，不回写数据库原始记录；非字符串原样保留。
        """
        if isinstance(value, dict):
            return {key: TaskActionService._redact_node(item) for key, item in value.items()}
        if isinstance(value, list):
            return [TaskActionService._redact_node(item) for item in value]
        if isinstance(value, str):
            return redact(value)
        return value
