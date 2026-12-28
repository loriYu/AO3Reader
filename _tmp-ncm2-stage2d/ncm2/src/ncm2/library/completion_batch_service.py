"""B2-b/2：完结扫描结果受控批量回写编排。

把既有只读 :class:`CompletionScanService` 的建议与 :class:`PendingService` 的受控
完结回写串成闭环：

- 扫描结果先只读展示，不落库；
- 用户勾选确认后，逐本把选定的完结状态经受既有审计 / 准入闸门落库；
- 扫描建议与当前状态、人工目标不一致时记为「人工覆盖」，不做自动覆盖；
- 逐本报告成功 / 失败 / 跳过及原因，单本失败不伪装整批成功。

不另建写入通道：完结状态回写一律走 :meth:`PendingService.confirm_completion`，
其审计前置、事务闭环与乐观并发口径保持不变。
"""

from __future__ import annotations

from typing import Any, Sequence

from .models import COMPLETION_UNKNOWN
from .orm import BookRow
from .pending_service import PendingService


class CompletionBatchService:
    """完结扫描批量回写编排（扫描只读 + 受控回写委派）。"""

    def __init__(self, db: Any, pending: PendingService, scan_service: Any = None) -> None:
        self._db = db
        self._pending = pending
        self._scan = scan_service

    def scan(self, book_ids: Sequence[str] | None = None) -> list[Any]:
        """只读扫描建议；无扫描服务时返回空列表并由调用方记差异。"""
        if self._scan is None:
            return []
        return self._scan.scan(list(book_ids) if book_ids else None)

    def apply(
        self,
        choices: dict[str, str],
        *,
        actor: str,
        task_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """逐本受控回写完结状态。

        ``choices`` 为 ``{book_id: 目标完结状态}``；目标必须由用户显式选定。
        扫描建议与目标不一致时记 ``override`` 标记，属人工覆盖而非自动覆盖。
        """
        suggestions = {r.book_id: r for r in self.scan(list(choices.keys()))}
        results: list[dict[str, Any]] = []
        for book_id, target in choices.items():
            scan = suggestions.get(book_id)
            suggestion = getattr(scan, "suggestion", "") or ""
            override = bool(
                suggestion and suggestion != COMPLETION_UNKNOWN and target != suggestion
            )
            if self._current_completion(book_id) == target:
                results.append({
                    "book_id": book_id, "ok": True, "outcome": "skipped",
                    "reason": "与当前状态一致，无需修改", "changed": False,
                    "override": override,
                })
                continue
            try:
                result = self._pending.confirm_completion(
                    book_id, target, actor=actor, task_id=task_id,
                )
            except Exception as exc:  # noqa: BLE001 - 逐本兜底，不抛断整批
                results.append({
                    "book_id": book_id, "ok": False, "outcome": "denied",
                    "reason": str(exc), "changed": False, "override": override,
                })
                continue
            results.append({
                "book_id": book_id,
                "ok": bool(result.get("ok")),
                "outcome": "success" if result.get("ok") else "failed",
                "reason": result.get("reason", ""),
                "changed": bool(result.get("ok")),
                "override": override,
                "audit_state": result.get("audit_state", ""),
            })
        return results

    def send_to_pending(
        self,
        book_ids: Sequence[str],
        *,
        actor: str = "ui-local",
        task_id: str | None = None,
        note: str = "",
    ) -> list[dict[str, Any]]:
        """把扫描后仍需进一步处理的资料送入既有待整理流程（委派 PendingService 审计链路）。"""
        if not book_ids:
            return []
        return self._pending.mark_pending(
            list(book_ids), actor=actor, task_id=task_id, note=note,
        )

    def _current_completion(self, book_id: str) -> str:
        with self._db.session() as s:
            row = s.get(BookRow, book_id)
            return "" if row is None else (row.completion or "")
