"""云端删除任务 handler（接入 M6 任务中心，E3 隔离闭环）。

参数持久化在任务 ``params_json``：``{"delete_task_ids": [...]}``；逐条经
:class:`~ncm2.cloud.delete_service.DeleteService` 执行已授权、已二次确认的删除任务，
进度 / 结果 / 失败原因留痕到 M6；收到取消请求即中断后续条目，已落库任务保留，
不自动重放或覆盖远端。

边界（与既有上传 / 归档 / 入库 handler 同一口径）：
- 授权 / 确认 / 版本身份复核在 DeleteService 编排层完成（D 链既有闸门、grant ONCE /
  ``max_uses=1``、一次性确认凭证、执行前复核）；本 handler 只做执行消费通道，不在
  handler 内拼装授权对象或凭证；
- 任务创建的可信入口为 :class:`~ncm2.tasks.grant_task_service.GrantedTaskService`；
  本批隔离形态由既有删除编排服务直接登记任务，handler 不伪装可信授权通道；
- 全程隔离 mock 传输，不连真实云盘、不持真实凭据；不执行覆盖 / 移动 / 复制 /
  迁移等动作，不凭本地无记录删除远端对象。
"""

from __future__ import annotations

import json
from typing import Any

from ..tasks.status import TaskStatus

#: handler 注册到 M6 的任务类型。
TASK_TYPE_CLOUD_DELETE = "cloud-delete"


def build_delete_handler(svc: Any, repo: Any):
    """构造 ``cloud-delete`` 云端删除任务 handler。

    Parameters
    ----------
    svc:
        :class:`~ncm2.cloud.delete_service.DeleteService` 实例。
    repo:
        M6 任务仓储（:class:`~ncm2.tasks.repository.TaskRepository`）。
    """

    def handler(task: Any, entry: Any) -> dict[str, Any]:
        params = json.loads(task.params_json) if task.params_json else {}
        ids = params.get("delete_task_ids") or []
        if not isinstance(ids, list) and ids:
            ids = [ids]
        total = len(ids)
        repo.update_progress(task.task_id, stage="云端删除", done=0, total=total)

        results: list[dict[str, Any]] = []
        done = 0
        for delete_id in ids:
            record = repo.get(task.task_id)
            if record is not None and record.status == TaskStatus.CANCEL_REQUESTED.value:
                # 取消请求：中断后续条目；已落库任务保留，不补删。
                break
            try:
                view = svc.execute_authorized(delete_id)
                # 仅远端复核确认对象已不存在（completed / gone）记成功；失败、
                # 仍存在、不确定、待核验一律不算成功，不伪装闭环。
                results.append({
                    "delete_task_id": delete_id,
                    "ok": view.stage == "completed",
                    "stage": view.stage,
                    "verify_state": view.verify_state,
                    "error_kind": view.error_kind,
                })
            except Exception as exc:  # noqa: BLE001 - 单条失败不阻断其余条目
                results.append({
                    "delete_task_id": delete_id,
                    "ok": False,
                    "stage": "failed",
                    "verify_state": "unverified",
                    "error_kind": type(exc).__name__,
                })
            done += 1
            repo.update_progress(task.task_id, done=done, total=total)

        ok = sum(1 for r in results if r["ok"])
        return {
            "summary": f"成功 {ok}/{total}",
            "results": results,
        }

    return handler
