"""完结扫描任务 handler（接入 M6 任务中心，只读）。

参数持久化在任务 ``params_json``：``{"book_ids": [...]}``（可选，缺省扫全部候选）。
handler 只调用 :class:`CompletionScanService` 的只读扫描；不写库、不动文件，
进度 / 结果 / 失败原因留痕到任务中心。收到取消请求即中断后续受理。

与入库 / 归档不同：完结扫描是纯只读动作，不经受保护副作用授权绑定；任务创建仍走
既有任务中心入口，不在本 handler 内另造后台线程或定时任务。
"""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from ..tasks.status import TaskStatus


def build_completion_scan_handler(svc: Any, repo: Any):
    """构造 ``completion-scan`` 只读扫描任务 handler。"""

    def handler(task: Any, entry: Any) -> dict[str, Any]:
        params = json.loads(task.params_json) if task.params_json else {}
        book_ids = params.get("book_ids") or None

        def _cancel_check() -> bool:
            return repo.get(task.task_id).status == TaskStatus.CANCEL_REQUESTED.value

        def _progress(index: int, total: int) -> None:
            repo.update_progress(
                task.task_id, stage="完结扫描", done=index, total=total,
            )

        results = svc.scan(
            book_ids=book_ids, cancel_check=_cancel_check, progress=_progress,
        )
        summaries = [asdict(r) for r in results]
        counts = {
            "total": len(results),
            "finished": sum(1 for r in results if r.suggestion == "已完结"),
            "unfinished": sum(1 for r in results if r.suggestion == "未完结"),
            "unknown": sum(1 for r in results if r.suggestion == "未知"),
        }
        return {
            "summary": f"完结扫描完成：{counts['total']} 本"
                       f"（已完结 {counts['finished']} / 未完结 {counts['unfinished']}"
                       f" / 未知 {counts['unknown']}）",
            "results": summaries,
            "counts": counts,
        }

    return handler
