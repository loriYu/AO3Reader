"""任务中心本地动作编排（B2-a）。

职责边界（对齐 NCM1 ``TasksPage`` 的本地动作，不引入云端 / 删除书库能力）：

- 取消排队 / 进行中任务；失败任务重新入队；查看任务详情；清理已结束任务记录；
- 所有写侧动作（取消请求、重试入队、清理记录）必须经既有审计门禁：审计服务
  未装配、意图未持久化、STARTED 未持久化时，在任何副作用之前 fail-closed；
- 重试只允许从 ``FAILED`` 发起：``SUCCEEDED`` 已提交成功副作用，不得重复执行；
  重试以原任务类型 / 参数 / 上下文登记一条新任务记录，旧失败记录保留为历史，
  不覆盖、不复活；
- 批量重试（``retry_many``）逐条走既有单任务门禁，结果区分成功 / 失败 / 跳过及
  原因，单项失败不掩盖其余条目；不引入自动重试调度器、父子任务 DAG、常驻线程 /
  定时器或通用批处理框架；
- 清理记录只删除任务主表及其事件 / 日志 / 结果，不删除书籍、正文文件或归档；
- 详情为只读；消息 / 错误经既有脱敏口径输出。

不做：云端任务重试 / 取消、压缩包密码续跑、记录之外的任何书库写操作。

版本更新 / 定版类任务（对齐 NCM1 ``TaskType.VERSION_UPDATE``）：NCM2 尚未迁入
独立定版任务链路（四项高级版本动作属后续准入，见功能映射表）。本批批量重试
识别到这类任务只标记为跳过，原因记为“定版合并链路尚未迁入 N2”，**不**创建新的
可执行任务，**不**以归档写入任务代替；未来链路迁入后，再在此把多条失败定版任务
合并为一条批量定版任务（对齐 N1 ``retry_many`` 的合并语义）。当前 ``merged_tasks``
/ ``merged_books`` 恒为 0，属挂账扩展位置，不是已迁移能力或永久排除项。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from ..security.audit_service import redact
from ..security.result import Outcome
from .errors import InvalidTransitionError, TaskNotFoundError
from .models import TaskRecord
from .repository import TaskRepository
from .scheduler import TaskScheduler
from .status import TaskStatus


class TaskActionDeniedError(RuntimeError):
    """任务动作被安全门禁阻断（审计不可用 / 状态不允许 / 要素不符）。"""


# 未来 NCM2 迁入独立定版 / 版本更新任务链路后，在此登记其任务类型标识；当前 N2
# 尚未迁入该类型，故集合为空，定版类只按 N1 VERSION_UPDATE 真实载荷特征识别。
_VERSION_UPDATE_TYPES: frozenset[str] = frozenset()

# 定版类跳过原因：批量合并不在本批迁入，禁止以归档写入任务代替。
_VERSION_UPDATE_SKIP_REASON = "定版合并链路尚未迁入 N2"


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
    # 批量重试（逐条走既有单任务门禁）
    # ------------------------------------------------------------------

    def retry_many(self, task_ids: list[str], *, actor: str = "local") -> dict[str, Any]:
        """批量重试：普通失败任务逐条登记重试，定版 / 不可重试 / 无效条目分别记跳过。

        - 每条独立判定、独立走 ``retry_failed`` 既有门禁（状态 / 审计 / 授权句柄口径
          不变）；单条失败只记到该条目，不中断、不掩盖其余条目；
        - 结果 ``results`` 逐项保留 ``task_id / category / outcome / reason``，成功条目
          另带 ``new_task_id``；汇总 ``retried / failed / skipped`` 与 ``ok``（无失败
          即整体通过；跳过不算失败）；
        - 定版 / 版本更新类本轮不合并、不入队，``merged_tasks / merged_books`` 恒 0；
        - 不创建常驻线程 / 定时器 / 后台循环，不执行真实导入，不连云端。
        """
        selected = ["" if x is None else str(x) for x in (task_ids or [])]
        results: list[dict[str, Any]] = []
        seen: set[str] = set()

        for raw in selected:
            task_id = (raw or "").strip()
            if not task_id:
                results.append(self._batch_entry("", "invalid", "skipped", "任务标识为空"))
                continue
            if task_id in seen:
                results.append(
                    self._batch_entry(task_id, "invalid", "skipped", "重复选择，本批已处理")
                )
                continue
            seen.add(task_id)

            try:
                record = self._repo.get(task_id)
            except TaskNotFoundError:
                results.append(
                    self._batch_entry(task_id, "invalid", "skipped", "任务记录不存在")
                )
                continue

            params = self._repo.params(record)
            if self._is_version_update(record, params):
                results.append(
                    self._batch_entry(
                        task_id, "version_update", "skipped", _VERSION_UPDATE_SKIP_REASON
                    )
                )
                continue

            status = TaskStatus(record.status)
            if status is not TaskStatus.FAILED:
                results.append(
                    self._batch_entry(
                        task_id, "unavailable", "skipped",
                        f"状态 {status.value} 不可重试",
                    )
                )
                continue

            try:
                outcome = self.retry_failed(task_id, actor=actor)
                results.append(
                    self._batch_entry(
                        task_id, "retry", "success", "已登记重试任务",
                        new_task_id=str(outcome.get("new_task_id") or ""),
                    )
                )
            except TaskActionDeniedError as exc:
                results.append(
                    self._batch_entry(task_id, "retry", "failed", f"门禁拒绝: {exc}")
                )
            except Exception as exc:  # noqa: BLE001 - 单项异常不中断其余条目
                results.append(
                    self._batch_entry(
                        task_id, "retry", "failed", f"{type(exc).__name__}: {exc}"
                    )
                )

        summary = {
            "retried": sum(r["outcome"] == "success" for r in results),
            "failed": sum(r["outcome"] == "failed" for r in results),
            "skipped": sum(r["outcome"] == "skipped" for r in results),
            # 定版合并挂账：链路迁入后在此回填合并任务数 / 合并书目数。
            "merged_tasks": 0,
            "merged_books": 0,
        }
        return {"ok": summary["failed"] == 0, **summary, "results": results}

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

    @staticmethod
    def _is_version_update(record: TaskRecord, params: dict[str, Any]) -> bool:
        """判定是否为定版 / 版本更新类任务（对齐 N1 ``VERSION_UPDATE``）。

        依据任务类型标识与真实载荷字段，不靠任务名猜测：
        - 类型命中 ``_VERSION_UPDATE_TYPES``（本轮为空，未来链路迁入后登记）；
        - 或载荷含批量 ``items``（非空 dict 列表，对齐 N1 合并项结构）；
        - 或同时含 ``book_id`` 与 ``keep_file_id``（对齐 N1 单本留版载荷）。
        """
        if record.task_type in _VERSION_UPDATE_TYPES:
            return True
        items = params.get("items")
        if isinstance(items, list) and items and all(isinstance(i, dict) for i in items):
            return True
        book_id = str(params.get("book_id") or "").strip()
        keep_id = str(params.get("keep_file_id") or "").strip()
        return bool(book_id and keep_id)

    @staticmethod
    def _batch_entry(
        task_id: str, category: str, outcome: str, reason: str,
        *, new_task_id: str = "",
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "task_id": task_id,
            "category": category,
            "outcome": outcome,
            "reason": reason,
        }
        if new_task_id:
            entry["new_task_id"] = new_task_id
        return entry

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
