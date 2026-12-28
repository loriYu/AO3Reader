"""B2 R1 任务详情隐私展示隔离测试（offscreen，不连正式库 / 云端）。

覆盖：隐私开启时任务名 / 错误 / 事件 / 日志 / 摘要 / 结果明细递归脱敏；
隐私关闭正常展示；结果明细嵌套字典 / 列表 / 字符串逐层处理；脱敏不改库原始记录。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.security.audit_service import AuditService
from ncm2.tasks import TaskActionService, TaskRepository, TaskScheduler
from ncm2.ui.presentation import PresentationController
from ncm2.ui.pages.tasks_page import TaskDetailDialog


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


def _services(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    repo = TaskRepository(db)
    sched = TaskScheduler(repo)
    audit = AuditService(db)
    return db, repo, sched, TaskActionService(repo, sched, audit=audit)


def _detail_payload() -> dict:
    return {
        "name": "河上月色",
        "contact": "x@example.com",
        "items": ["标签 河上月色", {"k": "token=zzz999"}],
    }


def _detail_dict() -> dict:
    return {
        "task_id": "t1",
        "name": "河上月色",
        "status": "FAILED",
        "task_type": "echo",
        "stage": "scan",
        "progress_done": 1,
        "progress_total": 3,
        "attempts": 1,
        "message": "处理 河上月色 完成",
        "error_code": "Boom",
        "error_message": "读取失败 token=abc123 x@example.com",
        "events": [{
            "from_status": "queued", "to_status": "running",
            "message": "开始 河上月色", "created_at": None,
        }],
        "logs": [{
            "level": "info", "stage": "x", "message": "日志 河上月色", "created_at": None,
        }],
        "result": {
            "outcome": "SUCCESS",
            "summary": "整理 河上月色",
            "detail": _detail_payload(),
        },
    }


def test_privacy_on_hides_name_error_events_logs_detail(qapp):
    pres = PresentationController(privacy=True)
    dialog = TaskDetailDialog(_detail_dict(), presentation=pres)
    text = dialog._render(_detail_dict())

    for secret in ("河上月色", "x@example.com", "abc123", "zzz999"):
        assert secret not in text, f"隐私开启时不应泄露 {secret}"
    # 走既有占位口径，而非空串旁路。
    assert "资料整理任务" in text
    assert "操作未能完成" in text


def test_privacy_off_shows_normal_info(qapp):
    pres = PresentationController(privacy=False)
    dialog = TaskDetailDialog(_detail_dict(), presentation=pres)
    text = dialog._render(_detail_dict())

    assert "河上月色" in text
    assert "整理 河上月色" in text
    # 非隐私模式仍保留服务层脱敏后的诊断结构；明细结构可见。
    assert "contact" in text
    assert "items" in text


def test_privacy_switch_reopens_with_latest_state(qapp):
    pres = PresentationController(privacy=True)
    dialog = TaskDetailDialog(_detail_dict(), presentation=pres)
    hidden = dialog._render(_detail_dict())
    assert "河上月色" not in hidden

    # 切换隐私关闭后，重新渲染必须遵守最新状态。
    pres.set_privacy_mode(False)
    reopened = dialog._render(_detail_dict())
    assert "河上月色" in reopened


def test_service_redacts_nested_detail_and_keeps_db_raw(tmp_path: Path):
    db, repo, _, svc = _services(tmp_path)
    rec = repo.create(task_type="echo", name="河上月色")
    repo.record_result(
        rec.task_id, "SUCCESS", summary="整理 河上月色", detail=_detail_payload(),
    )

    detail = svc.detail(rec.task_id)
    result_detail = detail["result"]["detail"]

    # 交付给界面的副本：嵌套字符串里的邮箱 / 令牌已脱敏。
    assert "x@example.com" not in result_detail["contact"]
    nested = result_detail["items"][1]
    assert "zzz999" not in nested["k"]

    # 数据库原始记录未被改写：明细 JSON 仍保留原始敏感值。
    raw = repo.result(rec.task_id)
    import json
    raw_payload = json.loads(raw.detail_json)
    assert raw_payload["contact"] == "x@example.com"
    assert raw_payload["items"][1]["k"] == "token=zzz999"
    db.close()
