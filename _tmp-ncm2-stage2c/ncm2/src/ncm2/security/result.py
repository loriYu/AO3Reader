"""执行结果分级（M5b）。

受保护操作结果必须可明确区分：
- SUCCESS：许可有效、校验通过、副作用完成；
- DENIED：无许可 / 伪造 / 要素不符 / 失效 / 越权，未产生副作用；
- FAILED：许可有效，但执行过程出错（IO 等），副作用未完成或部分失败；
- UNCERTAIN：异常中断后无法确认副作用是否落地，须安全复核，不得当作成功。
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Any


class Outcome(str, enum.Enum):
    SUCCESS = "success"
    DENIED = "denied"
    FAILED = "failed"
    UNCERTAIN = "uncertain"


@dataclass
class ExecutionResult:
    outcome: Outcome
    operation: str
    target: str
    permit_id: str | None = None
    reason: str = ""
    detail: str = ""
    payload: Any = None

    @property
    def ok(self) -> bool:
        return self.outcome is Outcome.SUCCESS

    @classmethod
    def success(
        cls, operation: str, target: str, payload: Any = None,
        permit_id: str | None = None,
    ) -> "ExecutionResult":
        return cls(Outcome.SUCCESS, operation, target, permit_id=permit_id, payload=payload)

    @classmethod
    def denied(
        cls, operation: str, target: str, reason: str,
        permit_id: str | None = None,
    ) -> "ExecutionResult":
        return cls(Outcome.DENIED, operation, target, permit_id=permit_id, reason=reason)

    @classmethod
    def failed(
        cls, operation: str, target: str, reason: str,
        permit_id: str | None = None, detail: str = "",
    ) -> "ExecutionResult":
        return cls(Outcome.FAILED, operation, target, permit_id=permit_id,
                   reason=reason, detail=detail)

    @classmethod
    def uncertain(
        cls, operation: str, target: str, reason: str,
        permit_id: str | None = None,
    ) -> "ExecutionResult":
        return cls(Outcome.UNCERTAIN, operation, target, permit_id=permit_id, reason=reason)
