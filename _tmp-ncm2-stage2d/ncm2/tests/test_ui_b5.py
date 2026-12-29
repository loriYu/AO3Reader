"""批次 B5 UI 集成测试：编辑对话框、操作记录页、批量整理任务接线（offscreen）。

不启动真实事件循环；offscreen 下构造控件并直接调用处理器方法断言结果。
隔离临时目录 + 隔离 SQLite，不触正式库与云端。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

BID1 = "a10000000000000000000000000001"
BID2 = "a10000000000000000000000000002"


@pytest.fixture(scope="session")
def qapp():
    yield QApplication.instance() or QApplication([])


def _assemble(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from ncm2.context import AppContext
    from ncm2.library.reader import LibraryReader
    from ncm2.library.seed import seed_sample
    from ncm2.library.tasks_reader import TaskReader
    from ncm2.library.writer import LibraryWriter
    from ncm2.tasks import TaskRepository, TaskScheduler
    from ncm2.ui.main_window import MainWindow

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext(isolated_test=True)
    db = ctx.attach_database()
    ctx.attach_protected_entry(db, isolated_test=True)
    entry = ctx.get("entry")
    seed_sample(db)
    reader = LibraryReader(db)
    task_reader = TaskReader(db)
    writer = LibraryWriter(db, entry)
    repo = TaskRepository(db)
    scheduler = TaskScheduler(repo, entry=entry)
    scheduler.start()
    window = MainWindow(
        reader, task_reader, writer=writer, repo=repo, scheduler=scheduler,
    )
    return ctx, db, reader, writer, repo, scheduler, window


def _wait(repo, task_type: str, status, timeout: float = 3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        tasks = repo.list(task_type=task_type)
        if tasks and tasks[0].status == status.value:
            return tasks[0]
        time.sleep(0.01)
    raise AssertionError(f"未进入 {status.value}")


def test_window_nav_has_records_page(qapp, tmp_path, monkeypatch):
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        labels = [window.nav.item(i).text() for i in range(window.nav.count())]
        assert labels == ["资料", "导入", "规则诊断", "内置规则", "任务中心", "操作记录"]
        assert window.records_page is not None
    finally:
        scheduler.stop()
        ctx.close()


def test_edit_dialog_preview_then_save_updates_library(qapp, tmp_path, monkeypatch):
    from ncm2.ui.dialogs import EditBookDialog
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        detail = reader.get_detail(BID1)
        dialog = EditBookDialog(writer, detail)
        dialog.title_edit.setText("界面改名")
        dialog._on_preview()
        assert dialog.preview_list.count() >= 1
        dialog._on_save()
        assert dialog.result() == QDialog.DialogCode.Accepted
        assert reader.get_detail(BID1).base.title == "界面改名"
        records = writer.list_records(BID1)
        assert len(records) == 1 and records[0].status == "ok"
    finally:
        scheduler.stop()
        ctx.close()


def test_records_page_lists_and_undo_restores(qapp, tmp_path, monkeypatch):
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        writer.apply_edit(BID1, {"title": "待撤销"})
        records_page = window.records_page
        records_page.refresh()
        assert records_page.table.rowCount() == 1
        op_id = writer.list_records(BID1)[0].op_id
        result = writer.undo(op_id)
        assert result.ok
        records_page.refresh()
        assert reader.get_detail(BID1).base.title == "河上月色"
        original = next(r for r in writer.list_records(BID1) if r.op_id == op_id)
        assert original.undone_at is not None
    finally:
        scheduler.stop()
        ctx.close()


def test_batch_dialog_preview_and_submit_task(qapp, tmp_path, monkeypatch):
    from ncm2.ui.dialogs import BatchEditDialog
    from ncm2.tasks import TaskStatus
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        dialog = BatchEditDialog(writer, [BID1, BID2])
        dialog.op_combo.setCurrentIndex(0)
        dialog._on_preview()
        assert dialog._preview.ok_count == 1
        dialog._on_confirm()
        assert dialog.result() == QDialog.DialogCode.Accepted
        op_type, draft, ids, scope = dialog.result_values()
        window._submit_batch(op_type, draft, ids, scope)
        task = _wait(repo, "batch-metadata", TaskStatus.SUCCEEDED)
        snap = repo.progress_snapshot(task.task_id)
        # 写回范围仅含有效条目 BID2，进度按实际范围计数。
        assert snap["progress_done"] == 1 and snap["progress_total"] == 1
        assert reader.get_detail(BID2).base.completion == "已完结"
    finally:
        scheduler.stop()
        ctx.close()


def test_ui_reading_does_not_write_without_edit(qapp, tmp_path, monkeypatch):
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        before = len(writer.list_records())
        window.library_page.refresh()
        window.tasks_page.refresh()
        window.records_page.refresh()
        after = len(writer.list_records())
        assert before == after
    finally:
        scheduler.stop()
        ctx.close()
