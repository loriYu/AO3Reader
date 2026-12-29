"""批次 B 定向修复：预览确认一致性（UI 层，offscreen）。

覆盖单条 / 批量对话框的预览闸门、表单变更失效、确认一致性核对，以及
任务提交参数与已确认预览完全一致。隔离临时目录 + 隔离 SQLite。
"""

from __future__ import annotations

import os
import time
from datetime import datetime
from pathlib import Path

import pytest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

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

    # 测试内不弹窗：warning / information 直接吞掉，避免 offscreen 模态阻塞。
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)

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


def _touch_stale(db, book_id: str) -> None:
    from ncm2.library.orm import BookRow
    with db.session() as s:
        row = s.get(BookRow, book_id)
        row.updated_at = datetime(2026, 1, 1, 0, 0, 0)


# ---- 单条编辑 ----

def test_single_save_blocked_without_preview(qapp, tmp_path, monkeypatch):
    from ncm2.ui.dialogs import EditBookDialog
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        detail = reader.get_detail(BID1)
        dialog = EditBookDialog(writer, detail)
        assert dialog._last_preview is None
        assert not dialog.save_btn.isEnabled()
        dialog._on_save()
        assert dialog.result() != QDialog.DialogCode.Accepted
        # 未预览不得写库。
        assert reader.get_detail(BID1).base.title == "河上月色"
    finally:
        scheduler.stop()
        ctx.close()


def test_single_form_change_invalidates_preview(qapp, tmp_path, monkeypatch):
    from ncm2.ui.dialogs import EditBookDialog
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        detail = reader.get_detail(BID1)
        dialog = EditBookDialog(writer, detail)
        dialog.title_edit.setText("预览用名")
        dialog._on_preview()
        assert dialog._last_preview is not None
        assert dialog.save_btn.isEnabled()

        # 表单再改动 → 旧预览立即失效。
        dialog.title_edit.setText("又改了")
        assert dialog._last_preview is None
        assert dialog._preview_draft is None
        assert not dialog.save_btn.isEnabled()
    finally:
        scheduler.stop()
        ctx.close()


def test_single_save_rejected_after_form_change(qapp, tmp_path, monkeypatch):
    from ncm2.ui.dialogs import EditBookDialog
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        detail = reader.get_detail(BID1)
        dialog = EditBookDialog(writer, detail)
        dialog.title_edit.setText("预览用名")
        dialog._on_preview()
        dialog.title_edit.setText("保存时已不一致")
        dialog._on_save()
        assert dialog.result() != QDialog.DialogCode.Accepted
        assert reader.get_detail(BID1).base.title == "河上月色"
    finally:
        scheduler.stop()
        ctx.close()


def test_single_save_rejected_after_db_change(qapp, tmp_path, monkeypatch):
    from ncm2.ui.dialogs import EditBookDialog
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        detail = reader.get_detail(BID1)
        dialog = EditBookDialog(writer, detail)
        dialog.title_edit.setText("预览用名")
        dialog._on_preview()
        # 预览后记录被外部改动，快照过期。
        _touch_stale(db, BID1)
        dialog._on_save()
        assert dialog.result() != QDialog.DialogCode.Accepted
        # 旧预览已被清除，必须重新预览。
        assert dialog._last_preview is None
        assert reader.get_detail(BID1).base.title == "河上月色"
    finally:
        scheduler.stop()
        ctx.close()


def test_single_repreview_then_save_accepted(qapp, tmp_path, monkeypatch):
    from ncm2.ui.dialogs import EditBookDialog
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        detail = reader.get_detail(BID1)
        dialog = EditBookDialog(writer, detail)
        dialog.title_edit.setText("第一轮名")
        dialog._on_preview()
        _touch_stale(db, BID1)
        dialog._on_save()
        assert dialog.result() != QDialog.DialogCode.Accepted

        # 重新预览取新快照，再次确认后写入。
        dialog.title_edit.setText("第二轮名")
        dialog._on_preview()
        dialog._on_save()
        assert dialog.result() == QDialog.DialogCode.Accepted
        assert reader.get_detail(BID1).base.title == "第二轮名"
    finally:
        scheduler.stop()
        ctx.close()


# ---- 批量整理 ----

def test_batch_confirm_blocked_without_preview(qapp, tmp_path, monkeypatch):
    from ncm2.ui.dialogs import BatchEditDialog
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        dialog = BatchEditDialog(writer, [BID1, BID2])
        assert dialog._preview is None
        assert not dialog.confirm_btn.isEnabled()
        dialog._on_confirm()
        assert dialog.result() != QDialog.DialogCode.Accepted
    finally:
        scheduler.stop()
        ctx.close()


def test_batch_op_change_invalidates_preview(qapp, tmp_path, monkeypatch):
    from ncm2.ui.dialogs import BatchEditDialog
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        dialog = BatchEditDialog(writer, [BID1, BID2])
        dialog.op_combo.setCurrentIndex(0)
        dialog._on_preview()
        assert dialog._preview is not None

        dialog.op_combo.setCurrentIndex(1)  # 切换操作类型
        assert dialog._preview is None
        assert not dialog.confirm_btn.isEnabled()
    finally:
        scheduler.stop()
        ctx.close()


def test_batch_value_change_invalidates_preview(qapp, tmp_path, monkeypatch):
    from ncm2.ui.dialogs import BatchEditDialog
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        dialog = BatchEditDialog(writer, [BID1, BID2])
        dialog.op_combo.setCurrentIndex(0)
        dialog._on_preview()
        assert dialog._preview is not None

        dialog.completion_combo.setCurrentIndex(1)  # 改取值
        assert dialog._preview is None
        assert not dialog.confirm_btn.isEnabled()
    finally:
        scheduler.stop()
        ctx.close()


def test_batch_selection_change_blocks_confirm(qapp, tmp_path, monkeypatch):
    from ncm2.ui.dialogs import BatchEditDialog
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        dialog = BatchEditDialog(writer, [BID1, BID2])
        dialog.op_combo.setCurrentIndex(0)
        dialog._on_preview()
        # 选中对象变化：模拟外层重新勾选。
        dialog._book_ids = [BID1]
        dialog._on_confirm()
        assert dialog.result() != QDialog.DialogCode.Accepted
        assert dialog._preview is None
    finally:
        scheduler.stop()
        ctx.close()


def test_batch_result_values_match_confirmed_preview(qapp, tmp_path, monkeypatch):
    from ncm2.ui.dialogs import BatchEditDialog
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        dialog = BatchEditDialog(writer, [BID1, BID2])
        dialog.op_combo.setCurrentIndex(0)
        dialog._on_preview()
        dialog._on_confirm()
        assert dialog.result() == QDialog.DialogCode.Accepted

        op_type, draft, ids, scope = dialog.result_values()
        assert op_type == dialog._preview_op
        assert draft == dialog._preview_draft
        assert ids == dialog._preview_ids
        assert scope == dialog._preview_scope
        # 写回范围只含预览有效条目：BID1 已完结无变更被排除，仅 BID2 进入范围。
        assert set(scope) == {BID2}
        assert all(v is not None for v in scope.values())
    finally:
        scheduler.stop()
        ctx.close()


def test_batch_submit_params_match_confirmed_preview(qapp, tmp_path, monkeypatch):
    import json
    from ncm2.ui.dialogs import BatchEditDialog
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        dialog = BatchEditDialog(writer, [BID1, BID2])
        dialog.op_combo.setCurrentIndex(0)
        dialog._on_preview()
        dialog._on_confirm()
        op_type, draft, ids, scope = dialog.result_values()
        window._submit_batch(op_type, draft, ids, scope)

        tasks = repo.list(task_type="batch-metadata")
        assert len(tasks) == 1
        params = json.loads(tasks[0].params_json)
        assert params["op"] == op_type
        assert params["draft"] == draft
        assert params["ids"] == ids
        assert params["scope"] == scope
    finally:
        scheduler.stop()
        ctx.close()


def test_batch_handler_rejects_legacy_params_without_scope(qapp, tmp_path, monkeypatch):
    """历史参数（仅旧 snapshots 键、无新 scope）不得被当作新白名单，整批拒绝。"""
    import json
    import types
    from ncm2.library.orm import BookRow
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        params = {
            "ids": [BID2],
            "op": "batch_completion",
            "draft": {"completion": "已完结"},
            "snapshots": {BID2: "2026-12-18T00:00:00+00:00"},
        }
        record = repo.create(task_type="batch-metadata", name="历史样例", params=params)
        task = types.SimpleNamespace(
            task_id=record.task_id, params_json=json.dumps(params),
        )

        result = window._batch_handler(task, ctx.get("entry"))
        results = result["results"]

        assert all(r["ok"] is False for r in results)
        assert all("范围" in (r["reason"] or "") for r in results)
        # 旧 snapshots 未被采纳为白名单：BID2 未被改写，无操作记录落库。
        with db.session() as s:
            assert s.get(BookRow, BID2).completion == "未完结"
        assert writer.list_records() == []
    finally:
        scheduler.stop()
        ctx.close()
