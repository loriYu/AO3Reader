"""本地入库任务 handler（接入 M6 任务中心）。

参数持久化在任务 ``params_json``：``{"paths": [...]}``；恢复时读原始路径，不重新生成
受理清单。逐条 / 分批经 :class:`IngestService` 处理；进度、结果、失败原因留痕到 M6；
收到取消请求即中断后续受理，已落库条目保留，不自动重放。
"""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from ...tasks.status import TaskStatus


def build_import_handler(svc: Any, repo: Any, grant_tasks: Any = None):
    """构造 ``import-books`` 本地入库任务 handler。

    ``grant_tasks`` 预留：本轮本地受理为隔离本地链路，不接云端授权绑定；生产可信链
    完整接线归后续批次。
    """

    def handler(task: Any, entry: Any) -> dict[str, Any]:
        params = json.loads(task.params_json) if task.params_json else {}
        raw_paths: list[str] = params.get("paths") or []
        total = len(raw_paths)
        repo.update_progress(task.task_id, stage="本地入库", done=0, total=total)

        def _cancel_check() -> bool:
            return repo.get(task.task_id).status == TaskStatus.CANCEL_REQUESTED.value

        report = svc.import_paths(
            raw_paths, task_id=task.task_id, cancel_check=_cancel_check,
        )
        results = [asdict(it) for it in report.items]
        repo.update_progress(task.task_id, done=report.total, total=total)

        return {
            "summary": report.summary_text(),
            "results": results,
            "counts": {
                "total": report.total,
                "ingested": report.ingested,
                "candidate": report.candidate,
                "duplicate": report.duplicate,
                "skipped": report.skipped,
                "unsupported": report.unsupported,
                "failed": report.failed,
            },
        }

    return handler
