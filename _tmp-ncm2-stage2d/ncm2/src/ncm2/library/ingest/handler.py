"""本地入库任务 handler（接入 M6 任务中心）。

参数持久化在任务 ``params_json``：``{"paths": [...]}``；恢复时读原始路径，不重新生成
受理清单。逐条 / 分批经 :class:`IngestService` 处理；进度、结果、失败原因留痕到 M6；
收到取消请求即中断后续受理，已落库条目保留，不自动重放。

生产可信链边界（挂账①，fail-closed）：
- 任务创建唯一可信入口是 :class:`GrantedTaskService`（``register_request`` → 人工
  ``confirm`` → ``confirm_and_enqueue``）；不得在生产装配层用 ``scheduler.submit``
  伪装成可信入口。
- 入库与归档不同：归档对象是既有 ``book_id``，入库是新建对象，受理前无法定型授权
  对象快照（book_id / file_id / hash）。该对象模型与真实 HOME/OFFICE 模式来源、
  PolicyGate 注入一并受挂账①阻断，本批不伪造对象集合、不重建绑定。
- ``grant_tasks`` 注入（生产形态）时，缺可信绑定即拒绝执行，不回退到无授权直跑；
  ``grant_tasks=None`` 仅用于隔离测试夹具（显式豁免），不作为生产形态。
"""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from ...tasks.grant_task_service import GrantTaskError
from ...tasks.status import TaskStatus


def build_import_handler(svc: Any, repo: Any, grant_tasks: Any = None):
    """构造 ``import-books`` 本地入库任务 handler。

    ``grant_tasks`` 为 :class:`GrantedTaskService` 注入点；生产形态下做可信绑定前置
    核验，隔离测试夹具传 ``None`` 走旧当场凭证链（豁免，非生产口径）。
    """

    def handler(task: Any, entry: Any) -> dict[str, Any]:
        # 生产形态 fail-closed：入库写库是受保护副作用，必须具备可信授权绑定。
        # 挂账①未解除 + 新入库对象授权快照模型未定型，本批不在无绑定下执行入库。
        if grant_tasks is not None:
            raise GrantTaskError(
                "入库任务生产可信绑定未接通：挂账①（ModeRegistry / 上下文提供者 / "
                "PolicyGate 未装配）及新入库对象授权快照模型未定型；任务创建须经 "
                "GrantedTaskService，本批不在无授权绑定下执行入库写库。"
            )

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
        # 文件夹递归枚举后，受理条目数可能多于提交路径数；收尾进度以流水线
        # 实际受理条目数为准，避免 done 大于初始 total 触发进度校验。
        repo.update_progress(
            task.task_id, done=report.total, total=max(total, report.total),
        )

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
                "unreliable": report.unreliable,
                "failed": report.failed,
            },
        }

    return handler
