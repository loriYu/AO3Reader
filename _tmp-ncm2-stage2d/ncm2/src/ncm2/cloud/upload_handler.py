"""云端上传任务 handler（接入 M6 任务中心，E2 隔离闭环）。

参数持久化在任务 ``params_json``：``{"upload_task_ids": [...]}``；逐条经
:class:`~ncm2.cloud.upload_service.UploadService` 执行阶段完成上传与远端核验，
进度 / 结果 / 失败原因留痕到 M6；收到取消请求即中断后续条目，已落库任务保留，
不自动重放或覆盖远端。

边界（与既有归档 / 入库 handler 同一口径）：
- 授权 / 确认 / 版本身份复核在 UploadService 编排层完成（D 链既有闸门、grant ONCE /
  ``max_uses=1``、覆盖确认凭证、执行前复核）；本 handler 只做执行消费通道，不在
  handler 内拼装授权对象或凭证；
- 任务创建的可信入口为 :class:`~ncm2.tasks.grant_task_service.GrantedTaskService`；
  本批隔离形态由既有上传编排服务直接登记任务，handler 不伪装可信授权通道；
- 全程隔离 mock 传输，不连真实云盘、不持真实凭据；不执行删除 / 覆盖既有对象的
  兜底动作。
"""

from __future__ import annotations

import json
from typing import Any

from ..tasks.status import TaskStatus

#: handler 注册到 M6 的任务类型。
TASK_TYPE_CLOUD_UPLOAD = "cloud-upload"


def build_upload_handler(svc: Any, repo: Any):
    """构造 ``cloud-upload`` 云端上传任务 handler。

    Parameters
    ----------
    svc:
        :class:`~ncm2.cloud.upload_service.UploadService` 实例。
    repo:
        M6 任务仓储（:class:`~ncm2.tasks.repository.TaskRepository`）。
    """

    def handler(task: Any, entry: Any) -> dict[str, Any]:
        params = json.loads(task.params_json) if task.params_json else {}
        ids = params.get("upload_task_ids") or []
        if not isinstance(ids, list) and ids:
            ids = [ids]
        total = len(ids)
        repo.update_progress(task.task_id, stage="云端上传", done=0, total=total)

        results: list[dict[str, Any]] = []
        done = 0
        for upload_id in ids:
            record = repo.get(task.task_id)
            if record is not None and record.status == TaskStatus.CANCEL_REQUESTED.value:
                # 取消请求：中断后续条目；已落库任务保留，不补传。
                break
            try:
                view = svc.execute(upload_id)
                results.append({
                    "upload_task_id": upload_id,
                    "ok": view.stage == "completed",
                    "stage": view.stage,
                    "verify_state": view.verify_state,
                    "error_kind": view.error_kind,
                })
            except Exception as exc:  # noqa: BLE001 - 单条失败不阻断其余条目
                results.append({
                    "upload_task_id": upload_id,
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
