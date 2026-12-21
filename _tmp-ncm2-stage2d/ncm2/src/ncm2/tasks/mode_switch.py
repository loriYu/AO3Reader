"""D6-B · 模式切换活动任务分类与双向处理（B-4 / B-5，R4 §4.1 / §8.3）。

按任务**真实持久化状态**（仓储状态机 + 授权记录类别 / 状态）把活动对象分为五类，
再按切换方向（HOME ⇄ OFFICE）逐类给出处理方式；分类不依据 UI 展示状态：

- ``RUNNING_CLOUD``：运行中云端任务；
- ``QUEUED_CLOUD``：排队 / 待执行云端任务；
- ``ISSUED_EXCEPTION``：已授权未消费（ISSUED 未消费）例外授权；
- ``LOCAL``：本地事务任务（两模式均允许）；
- ``TERMINAL``：已落定终态任务。

双向处理口径（R4 §4.1 表）：

HOME → OFFICE
- 运行中云端：下一安全检查点停止；已完成部分留痕，不继续后续云端动作；
- 排队云端：不入队执行，转待核验 / 待居家；
- ISSUED 未消费例外：置失效待重验（走 ``GrantService`` 既有过期 / 撤销路径），
  新模式下不再沿用旧例外授权；
- 本地任务：继续；终态：不动。

OFFICE → HOME
- 运行中云端：继续执行，执行前按当前 HOME 上下文重验（不自动续跑已失效部分）；
- 排队云端：可按居家准入重验；
- ISSUED 旧例外：不自动转为常规居家权限，保持原范围 / 来源；
- 本地任务：继续；终态：不动。

边界：
- 尚未执行的 ISSUED 授权不被当作已取得执行资格；切换后准入 / 重验仍走既有入口
  核验链，本服务不绕过执行前授权重验；
- 本编排层不臆断物理副作用结果：停止 / 出队对象的结果四态（SUCCESS / FAILED /
  INTERRUPTED / UNCERTAIN）由崩溃恢复三档（B-3）按实际痕迹核对落位；
- 不连接真实云盘、不写正式库；授权失效只走既有受控状态机路径，不放宽 ONCE /
  max_uses=1。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from ..security.audit_service import EVENT_MODE_SWITCH
from ..security.grant_service import GrantRecord, GrantService
from ..security.policy import Category, Mode
from .repository import TaskRepository
from .status import TaskStatus

# 五类桶标识。
BUCKET_RUNNING_CLOUD = "RUNNING_CLOUD"
BUCKET_QUEUED_CLOUD = "QUEUED_CLOUD"
BUCKET_ISSUED_EXCEPTION = "ISSUED_EXCEPTION"
BUCKET_LOCAL = "LOCAL"
BUCKET_TERMINAL = "TERMINAL"

# 处理方式标识（供审计明细与测试断言）。
HANDLE_STOP_CHECKPOINT = "stop_at_checkpoint"
HANDLE_DEQUEUE_REVIEW = "dequeue_pending_review"
HANDLE_INVALIDATE_GRANT = "invalidate_issued_grant"
HANDLE_CONTINUE = "continue_unchanged"
HANDLE_KEEP_SCOPE = "keep_exception_scope"
HANDLE_TERMINAL = "terminal_unchanged"

# 终态任务状态集合（与 status.py 终态口径一致，本地引用避免反向导入环）。
_TERMINAL = frozenset({TaskStatus.SUCCEEDED, TaskStatus.CANCELLED})


@dataclass(frozen=True)
class TaskClassification:
    """单个活动对象的分类结论（真实状态，非 UI 展示态）。"""

    task_id: str
    grant_id: Optional[str]
    bucket: str
    category: str
    status: str
    action: str
    source: str
    target_drive: str


@dataclass(frozen=True)
class HandlingResult:
    """分类对象在本次切换后的处理结果。"""

    classification: TaskClassification
    handling: str
    outcome_hint: str
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SwitchReport:
    """一次模式切换的分类计数、逐对象处理结果与审计事件句柄。"""

    before_mode: str
    after_mode: str
    mode_version: int
    direction: str
    counts: dict[str, int]
    handlings: tuple[HandlingResult, ...]
    event_id: str
    persisted: bool

    def handling_for(self, task_id: str) -> Optional[HandlingResult]:
        for item in self.handlings:
            if item.classification.task_id == task_id:
                return item
        return None


class ModeSwitchService:
    """模式切换分类编排：注册表定序 → 分类 → 双向处理 → 落 MODE_SWITCH 事件。"""

    def __init__(
        self,
        registry: Any,
        repo: TaskRepository,
        grant_service: GrantService | None = None,
        audit_service: Any = None,
    ) -> None:
        self._registry = registry
        self._repo = repo
        self._grants = grant_service
        self._audit = audit_service

    # ------------------------------------------------------------------ 分类

    def _grant_index(self) -> dict[str, GrantRecord]:
        """未消费授权按 task_id 建索引；无授权服务返回空表。"""
        index: dict[str, GrantRecord] = {}
        if self._grants is None:
            return index
        for record in self._grants.list_grants():
            if record.task_id:
                index[record.task_id] = record
        return index

    @staticmethod
    def _category_of(record: Optional[GrantRecord], params: dict[str, Any]) -> str:
        """对象类别：优先授权记录类别；无记录时按参数动作 / 目标盘保守判定。"""
        if record is not None and record.category:
            return record.category
        action = str(params.get("action") or "")
        drive = str(params.get("target_drive") or "")
        if action in {
            "cloud_read", "cloud_upload", "cloud_download", "download_baidu",
            "cloud_sync", "cloud_move", "cloud_delete",
        } or drive in {"cloud", "remote", "archive"}:
            return Category.CLOUD.value
        return Category.LOCAL.value

    def _classify(self) -> list[TaskClassification]:
        grant_index = self._grant_index()
        classifications: list[TaskClassification] = []
        for record in self._repo.list_active():
            status = TaskStatus(record.status)
            ctx = self._repo.context(record)
            params = self._repo.params(record)
            grant_id = str(ctx.get("grant_id") or "").strip() or None
            grant_record = grant_index.get(record.task_id)
            category = self._category_of(grant_record, params)
            action = (
                grant_record.action if grant_record is not None else str(params.get("action") or "")
            )
            source = grant_record.source if grant_record is not None else str(params.get("source") or "")
            target_drive = (
                grant_record.target_drive if grant_record is not None
                else str(params.get("target_drive") or "")
            )

            if status in _TERMINAL:
                bucket = BUCKET_TERMINAL
            elif status is TaskStatus.RUNNING:
                bucket = BUCKET_RUNNING_CLOUD if category == Category.CLOUD.value else BUCKET_LOCAL
            elif status is TaskStatus.QUEUED:
                bucket = BUCKET_QUEUED_CLOUD if category == Category.CLOUD.value else BUCKET_LOCAL
            elif grant_record is not None and grant_record.status == "issued":
                # 已授权未消费、任务尚未入队执行：不视为已取得执行资格，单列例外。
                bucket = BUCKET_ISSUED_EXCEPTION
            else:
                bucket = BUCKET_LOCAL

            classifications.append(
                TaskClassification(
                    task_id=record.task_id, grant_id=grant_id, bucket=bucket,
                    category=category, status=record.status, action=action,
                    source=source, target_drive=target_drive,
                )
            )
        return classifications

    # ------------------------------------------------------------------ 处理

    def _invalidate_issued(self, grant_id: str, reason: str) -> None:
        """ISSUED 未消费授权走既有过期路径置失效；不放宽一次性授权契约。"""
        if self._grants is None:
            return
        self._grants.expire(grant_id, reason)

    def _mark_pending_review(self, task_id: str, message: str) -> None:
        """停止 / 出队对象转 INTERRUPTED 待核验；状态机不允许时保留原状并留痕。"""
        try:
            self._repo.transition(task_id, TaskStatus.INTERRUPTED, message=message)
        except Exception:  # noqa: BLE001 - 非法转换不强行改写，留待受控核查
            self._repo.add_log(task_id, level="warn", stage="mode_switch", message=message)

    def _apply_home_to_office(self, items: list[TaskClassification]) -> list[HandlingResult]:
        results: list[HandlingResult] = []
        for item in items:
            if item.bucket is BUCKET_RUNNING_CLOUD:
                self._mark_pending_review(
                    item.task_id, "HOME→OFFICE：运行中云端任务于安全检查点停止，待核验",
                )
                results.append(HandlingResult(
                    item, HANDLE_STOP_CHECKPOINT, "INTERRUPTED",
                    {"note": "下一安全检查点停止；已完成部分留痕，不继续后续云端动作"},
                ))
            elif item.bucket is BUCKET_QUEUED_CLOUD:
                self._mark_pending_review(
                    item.task_id, "HOME→OFFICE：排队云端任务不入队，转待核验 / 待居家",
                )
                results.append(HandlingResult(
                    item, HANDLE_DEQUEUE_REVIEW, "INTERRUPTED",
                    {"note": "不入队执行；转待核验 / 待居家处理"},
                ))
            elif item.bucket is BUCKET_ISSUED_EXCEPTION:
                reason = "HOME→OFFICE：旧居家例外授权置失效待重验，办公模式不再沿用"
                if item.grant_id:
                    self._invalidate_issued(item.grant_id, reason)
                self._mark_pending_review(item.task_id, reason)
                results.append(HandlingResult(
                    item, HANDLE_INVALIDATE_GRANT, "INTERRUPTED",
                    {"grant_id": item.grant_id, "note": "授权置失效待重验，不自动续用"},
                ))
            elif item.bucket is BUCKET_TERMINAL:
                results.append(HandlingResult(
                    item, HANDLE_TERMINAL, "SUCCESS", {"note": "终态任务不动"},
                ))
            else:
                results.append(HandlingResult(
                    item, HANDLE_CONTINUE, "CONTINUE", {"note": "本地事务任务继续"},
                ))
        return results

    def _apply_office_to_home(self, items: list[TaskClassification]) -> list[HandlingResult]:
        results: list[HandlingResult] = []
        for item in items:
            if item.bucket is BUCKET_RUNNING_CLOUD:
                results.append(HandlingResult(
                    item, HANDLE_CONTINUE, "RECHECK_REQUIRED",
                    {"note": "继续执行；执行前按当前 HOME 上下文重验，不自动续跑已失效部分"},
                ))
            elif item.bucket is BUCKET_QUEUED_CLOUD:
                results.append(HandlingResult(
                    item, HANDLE_CONTINUE, "RECHECK_REQUIRED",
                    {"note": "可按居家准入重验；保持排队待重验，不绕过执行前核验"},
                ))
            elif item.bucket is BUCKET_ISSUED_EXCEPTION:
                results.append(HandlingResult(
                    item, HANDLE_KEEP_SCOPE, "KEEP_SCOPE",
                    {"note": "旧例外授权保持原范围 / 来源，不自动转为常规居家权限"},
                ))
            elif item.bucket is BUCKET_TERMINAL:
                results.append(HandlingResult(
                    item, HANDLE_TERMINAL, "SUCCESS", {"note": "终态任务不动"},
                ))
            else:
                results.append(HandlingResult(
                    item, HANDLE_CONTINUE, "CONTINUE", {"note": "本地事务任务继续"},
                ))
        return results

    # ------------------------------------------------------------------ 入口

    def switch_to(self, mode: str, authorization: str) -> SwitchReport:
        """执行模式切换：注册表原子定序 → 分类 → 双向处理 → 落 MODE_SWITCH 事件。"""
        switch = self._registry.switch_to(mode, authorization)
        before, after = switch.before, switch.after
        items = self._classify()

        direction = f"{before.mode}→{after.mode}"
        if after.mode == Mode.OFFICE.value and before.mode == Mode.HOME.value:
            handlings = self._apply_home_to_office(items)
        elif after.mode == Mode.HOME.value and before.mode == Mode.OFFICE.value:
            handlings = self._apply_office_to_home(items)
        else:
            # 首次进入 / 同模式等非双向切换：按不改变既有状态处理，仅留切换痕迹。
            handlings = [
                HandlingResult(item, HANDLE_CONTINUE, "CONTINUE", {"note": "非双向模式切换，状态不变更"})
                for item in items
            ]

        counts: dict[str, int] = {}
        for handling in handlings:
            counts[handling.classification.bucket] = counts.get(handling.classification.bucket, 0) + 1

        event_id, persisted = self._record_switch_event(
            before=before.mode, after=after.mode, mode_version=switch.version,
            direction=direction, counts=counts, handlings=handlings,
        )
        return SwitchReport(
            before_mode=before.mode, after_mode=after.mode, mode_version=switch.version,
            direction=direction, counts=counts, handlings=tuple(handlings),
            event_id=event_id, persisted=persisted,
        )

    def _record_switch_event(
        self, *, before: str, after: str, mode_version: int, direction: str,
        counts: dict[str, int], handlings: list[HandlingResult],
    ) -> tuple[str, bool]:
        """落 MODE_SWITCH 事件；审计服务缺失 / 不可用时不伪造已持久化记录。"""
        if self._audit is None:
            return "", False
        details = [
            {
                "task_id": h.classification.task_id,
                "grant_id": h.classification.grant_id,
                "bucket": h.classification.bucket,
                "category": h.classification.category,
                "action": h.classification.action,
                "handling": h.handling,
                "outcome_hint": h.outcome_hint,
            }
            for h in handlings
        ]
        detail = {
            "before_mode": before,
            "after_mode": after,
            "mode_version": mode_version,
            "direction": direction,
            "counts": counts,
            "tasks": details,
        }
        try:
            event_id, persisted = self._audit.record_event(
                EVENT_MODE_SWITCH,
                mode=after,
                action="mode_switch",
                category="mode",
                result="switched",
                reason=direction,
                detail=detail,
            )
            return event_id, persisted
        except Exception:  # noqa: BLE001 - 审计失败不改变分类处理结论
            return "", False
