"""B1 档2 端到端：真实隔离试用导入 → 待整理页确认完结状态 → 落库 → 重读一致。

链路（不复用 seed 样例、不直插 BookRow、不直接构造任务结果）：
1. ``build_trial_application`` 装配隔离试用形态（独立 SQLite / 独立试用根目录，复用既有
   IngestService / build_import_handler / 任务中心 / 审计闸门）；
2. 真实 TXT（结尾无完结 / 未完标记，完结探测保留未知）经导入链路落库，进入待整理；
3. 待整理页选中条目，经实际「确认完结状态」按钮信号走受控写回；
4. 隔离 SQLite 重读、资料库列表 / 详情一致；重建待整理服务实例后重读仍一致；
5. 原始导入文件字节 / 指纹不变，未触发归档、清洗、版本覆盖或云端任务。

边界：隔离临时目录 + 隔离 SQLite；不连正式库 / 正式资料目录 / 真实云端。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402
from sqlalchemy import select  # noqa: E402

from ncm2.library import models  # noqa: E402
from ncm2.library.ingest.models import STATE_INGESTED  # noqa: E402
from ncm2.library.orm import (  # noqa: E402
    ArchiveEntryRow,
    BookRow,
    CleanTaskRow,
    DeleteTaskRow,
    UploadTaskRow,
)
from ncm2.library.pending_service import PendingService  # noqa: E402
from ncm2.security.audit_service import AuditService  # noqa: E402
from ncm2.ui.dialogs import EditBookDialog  # noqa: E402
from ncm2.ui.pages.import_page import IMPORT_TASK_TYPE  # noqa: E402
from ncm2.ui.trial_app import build_trial_application  # noqa: E402

# 结尾无完结 / 未完标记、段落收束完整：完结探测保留未知，进入待整理。
BODY = "第一章 开头。\n" + "正文铺陈情节与人物对话，细节完整。" * 20 + "段落自然收束。"
TERMINAL = {"succeeded", "failed"}
_ROLE_BOOK_ID = Qt.UserRole + 1


@pytest.fixture(scope="session")
def qapp():
    yield QApplication.instance() or QApplication([])


def _assemble(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path / "prod"))
    monkeypatch.setenv("NCM2_TRIAL_DATA_DIR", str(tmp_path / "trial"))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(
        EditBookDialog, "exec", lambda self: QDialog.DialogCode.Accepted,
    )
    return build_trial_application([])


def _wait_terminal(repo, timeout: float = 3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        tasks = repo.list(task_type=IMPORT_TASK_TYPE)
        if tasks and tasks[-1].status in TERMINAL:
            return tasks[-1]
        time.sleep(0.01)
    raise AssertionError("导入任务未进入终态")


def test_trial_import_then_confirm_completion_e2e(qapp, tmp_path, monkeypatch):
    app = _assemble(tmp_path, monkeypatch)
    try:
        paths = app.paths
        paths.library.mkdir(parents=True, exist_ok=True)
        txt = paths.library / "试用-完结待核.txt"
        # 二进制写入，避免 Windows 文本模式把 LF 翻译成 CRLF 造成与原始字节基线不一致。
        original_bytes = BODY.encode("utf-8")
        txt.write_bytes(original_bytes)
        original_size = len(original_bytes)

        assert app.reader.list_page()[1] == []

        app.window.import_page._submit_import([str(txt)])
        task = _wait_terminal(app.repo)
        result = app.task_reader.get_result(task.task_id)
        assert result is not None
        items = result["detail"].get("results", [])
        ingested = [it for it in items if it.get("state") == STATE_INGESTED]
        assert len(ingested) == 1
        book_id = ingested[0].get("book_id", "")
        assert book_id

        # 导入基线：一本书，完结状态待核，进入待整理。
        with app.db.session() as s:
            row = s.get(BookRow, book_id)
            assert row.completion == models.COMPLETION_UNKNOWN
            assert row.needs_confirm is True

        # 切到待整理页签，选中该条目。
        nav = app.window.nav
        pending_row = next(i for i in range(nav.count()) if nav.item(i).text() == "待整理")
        nav.setCurrentRow(pending_row)
        page = app.window.pending_page
        page.refresh()

        row_item = next(
            page.list_widget.item(i) for i in range(page.list_widget.count())
            if page.list_widget.item(i).data(_ROLE_BOOK_ID) == book_id
        )
        page.list_widget.setCurrentRow(page.list_widget.row(row_item))
        page._on_item_clicked(row_item)

        # 选择「已完结」并经实际按钮信号触发受控写回。
        page.completion_target.setCurrentIndex(
            next(i for i in range(page.completion_target.count())
                 if page.completion_target.itemData(i) == models.COMPLETION_FINISHED)
        )
        page.completion_btn.click()

        # 落库：完结状态已确认，无残留原因，离开待整理。
        with app.db.session() as s:
            row = s.get(BookRow, book_id)
            assert row.completion == models.COMPLETION_FINISHED
            assert row.confirmed is True
            assert row.needs_confirm is False

        # 资料库列表与详情重读一致。
        detail = app.reader.get_detail(book_id)
        _, rows = app.reader.list_page()
        listed = next(r for r in rows if r.book_id == book_id)
        assert detail.base.completion == listed.completion == models.COMPLETION_FINISHED

        # 重建待整理服务实例（模拟退出后重新进入），重读仍一致。
        rebuilt = PendingService(app.db, audit=AuditService(app.db))
        pending_ids = {i.book_id for i in rebuilt.list_pending()}
        assert book_id not in pending_ids
        with app.db.session() as s:
            again = s.get(BookRow, book_id)
            assert again.completion == models.COMPLETION_FINISHED
            assert again.needs_confirm is False

        # 原始文件字节 / 大小未变；未触发归档、清洗、版本覆盖或云端任务。
        assert txt.read_bytes() == original_bytes
        assert original_size == len(original_bytes)
        assert _count(app.db, ArchiveEntryRow) == 0
        assert _count(app.db, CleanTaskRow) == 0
        assert _count(app.db, UploadTaskRow) == 0
        assert _count(app.db, DeleteTaskRow) == 0
    finally:
        app.close()


def _count(db, model) -> int:
    with db.session() as s:
        return len(s.scalars(select(model)).all())
