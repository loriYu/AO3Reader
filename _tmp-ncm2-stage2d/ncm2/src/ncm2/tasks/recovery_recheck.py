"""D6-B · 崩溃恢复三档受控核对（B-3 / B-5，R4 §4.2.3 / §3.4 / §8.3）。

重启后扫描未闭环执行意图，**以实际副作用痕迹核对**为准分三档落位，不凭
``STARTED`` 推断成功，也不凭旧记忆自动重跑业务副作用：

- ``none``（能确认未产生副作用）：不沿用过期启动资格；重新按当前模式准入，
  意图保持待重验，不自动重跑；
- ``success``（能确认副作用已成功落地）：补记 ``SUCCESS``，不重复执行；
- ``uncertain``（无法确认副作用是否落地）：置 ``UNCERTAIN`` 进安全核查，
  不自动重跑。

恢复过程不重新执行业务副作用；痕迹核对由注入的 ``trace_checker`` 按实际
文件 / 库痕迹判定，隔离测试用临时目录与隔离库。未注入核对器时保守归为
``uncertain``（fail-safe，不自动重跑）。

边界：
- 补写幂等、可去重：同一意图多次核对只产生一条对应结果事件，不重复产生副作用；
- 审计服务缺失 / 不可用时不伪造已持久化记录；
- 不改变 D5 授权模型与 ONCE / max_uses=1；本服务不消费 / 占用授权。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from ..security.audit_service import EVENT_RECHECK_ON_RECOVERY
from ..security.result import Outcome

# 痕迹核对三态（实际副作用是否落地）。
TRACE_NONE = "none"
TRACE_SUCCESS = "success"
TRACE_UNCERTAIN = "uncertain"

# 恢复重验结论（RECHECK_ON_RECOVERY 事件 result 取值）。
RECHECK_REENTER = "recheck_reenter"
RECHECK_SUCCESS = "verified_success"
RECHECK_UNCERTAIN = "uncertain"

# 痕迹核对钩子：接收意图 dict，返回上述三态之一。
TraceChecker = Callable[[dict[str, Any]], str]

_VALID_TRACES = frozenset({TRACE_NONE, TRACE_SUCCESS, TRACE_UNCERTAIN})


@dataclass(frozen=True)
class RecoveryEntry:
    """单条未闭环意图的恢复核对结论。"""

    intent_id: str
    task_id: Optional[str]
    grant_id: Optional[str]
    trace: str
    conclusion: str
    event_id: str
    persisted: bool
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RecoveryReport:
    entries: tuple[RecoveryEntry, ...]

    def by_task(self, task_id: str) -> Optional[RecoveryEntry]:
        for entry in self.entries:
            if entry.task_id == task_id:
                return entry
        return None

    def conclusions(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for entry in self.entries:
            counts[entry.conclusion] = counts.get(entry.conclusion, 0) + 1
        return counts


class RecoveryRecheckService:
    """重启后未闭环意图的三档受控核对与幂等补写。"""

    def __init__(
        self,
        audit_service: Any,
        trace_checker: TraceChecker | None = None,
    ) -> None:
        self._audit = audit_service
        self._checker = trace_checker

    # ------------------------------------------------------------------ 核对

    def _check_trace(self, intent: dict[str, Any]) -> str:
        if self._checker is None:
            return TRACE_UNCERTAIN
        try:
            trace = str(self._checker(intent) or "").strip().lower()
        except Exception:  # noqa: BLE001 - 核对器异常保守归不确定
            return TRACE_UNCERTAIN
        return trace if trace in _VALID_TRACES else TRACE_UNCERTAIN

    def reconcile_unfinished(self) -> RecoveryReport:
        """扫描未闭环意图，按实际痕迹分档核对并落 RECHECK_ON_RECOVERY 事件。"""
        entries: list[RecoveryEntry] = []
        if self._audit is None:
            return RecoveryReport(entries=())

        pending = self._audit.list_unfinished_intents()
        for intent in pending:
            entries.append(self._reconcile_one(intent))
        return RecoveryReport(entries=tuple(entries))

    def _reconcile_one(self, intent: dict[str, Any]) -> RecoveryEntry:
        intent_id = str(intent.get("intent_id") or "")
        task_id = intent.get("task_id")
        grant_id = intent.get("grant_id")
        trace = self._check_trace(intent)

        if trace == TRACE_SUCCESS:
            # 确认已成功落地：幂等补记 SUCCESS，不重复执行业务副作用。
            self._audit.replay_repair(intent_id, verified_outcome=Outcome.SUCCESS)
            conclusion = RECHECK_SUCCESS
        elif trace == TRACE_NONE:
            # 未产生副作用：不沿用旧资格；保持待重验，由显式重准入重新走入口核验。
            conclusion = RECHECK_REENTER
        else:
            # 无法确认：置 UNCERTAIN 进安全核查，不自动重跑。
            self._audit.replay_repair(intent_id, verified_outcome=Outcome.UNCERTAIN)
            conclusion = RECHECK_UNCERTAIN

        event_id, persisted = self._record_recheck(
            intent_id=intent_id, task_id=task_id, grant_id=grant_id,
            trace=trace, conclusion=conclusion, intent=intent,
        )
        return RecoveryEntry(
            intent_id=intent_id, task_id=task_id, grant_id=grant_id,
            trace=trace, conclusion=conclusion, event_id=event_id,
            persisted=persisted,
            detail={
                "mode_snapshot": intent.get("mode_snapshot", ""),
                "mode_version": intent.get("mode_version", ""),
                "action": intent.get("action", ""),
                "status": intent.get("status", ""),
            },
        )

    def _record_recheck(
        self, *, intent_id: str, task_id: Optional[str], grant_id: Optional[str],
        trace: str, conclusion: str, intent: dict[str, Any],
    ) -> tuple[str, bool]:
        """落 RECHECK_ON_RECOVERY 事件；审计不可用时不伪造记录。"""
        detail = {
            "intent_id": intent_id,
            "trace": trace,
            "conclusion": conclusion,
            "mode_snapshot": intent.get("mode_snapshot", ""),
            "mode_version": intent.get("mode_version", ""),
        }
        try:
            event_id, persisted = self._audit.record_event(
                EVENT_RECHECK_ON_RECOVERY,
                task_id=task_id,
                grant_id=grant_id,
                action=intent.get("action", ""),
                category=intent.get("category", ""),
                mode=intent.get("mode_snapshot", ""),
                result=conclusion,
                reason=f"恢复核对：痕迹={trace}，结论={conclusion}",
                detail=detail,
                intent_id=intent_id,
            )
            return event_id, persisted
        except Exception:  # noqa: BLE001 - 审计失败不改变恢复三档结论
            return "", False
