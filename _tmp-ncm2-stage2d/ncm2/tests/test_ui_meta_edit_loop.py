"""D8-7 UI 端到端：详情页编辑 → 主窗口回调 → 隔离库落库 → 列表 / 详情重新读取一致。

隔离临时目录 + 隔离 SQLite；不连正式库、正式资料目录或云端。
走真实 ``MainWindow._submit_meta_edit`` 回调与 ``EditBookDialog`` 闸门，
不在 UI 层直连数据库会话。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

BID1 = "a10000000000000000000000000001"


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
    # 离线测试不弹模态消息框：warning / information 直返，避免阻塞事件循环。
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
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


def _open_dialog(window):
    from ncm2.ui.dialogs import EditBookDialog
    window._open_detail(BID1)
    detail = window._current_detail
    assert detail is not None
    return EditBookDialog(
        window._writer, detail, window,
        on_save=window._submit_meta_edit, presentation=window._pres,
    )


def test_edit_save_then_list_and_detail_consistent(qapp, tmp_path, monkeypatch):
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        dialog = _open_dialog(window)
        dialog.title_edit.setText("界面闭环书名")
        dialog.author_edit.setText("界面闭环作者")
        dialog.completion_combo.setCurrentIndex(
            next(i for i in range(dialog.completion_combo.count())
                 if dialog.completion_combo.itemData(i) == "未完结")
        )
        dialog.tags_edit.setText("日常、古风")
        dialog.rating_combo.setCurrentIndex(
            next(i for i in range(dialog.rating_combo.count())
                 if dialog.rating_combo.itemData(i) == 3)
        )
        dialog.summary_edit.setPlainText("界面闭环简介。")

        dialog._on_preview()
        assert dialog.preview_list.count() >= 1
        assert dialog.save_btn.isEnabled()
        dialog._on_save()
        assert dialog.result() == QDialog.DialogCode.Accepted

        # 对齐 _on_edit_detail 保存成功后的刷新：重开详情 + 列表刷新。
        window._open_detail(BID1)
        window.library_page.refresh()

        detail = reader.get_detail(BID1)
        _, rows = reader.list_page()
        row = next(r for r in rows if r.book_id == BID1)

        # 详情与列表行一致。
        assert detail.base.title == row.title == "界面闭环书名"
        assert detail.base.author == row.author == "界面闭环作者"
        assert detail.base.completion == row.completion == "未完结"
        assert detail.base.rating == row.rating == 3
        assert row.tag_text == "日常、古代"
        assert detail.summary == "界面闭环简介。"

        # 退出详情后重新读取，修改仍存在。
        reopened = reader.get_detail(BID1)
        assert reopened.base.title == "界面闭环书名"
        assert reopened.base.author == "界面闭环作者"
        records = writer.list_records(BID1)
        assert len(records) == 1 and records[0].status == "ok"
    finally:
        scheduler.stop()
        ctx.close()


def test_invalid_edit_does_not_save(qapp, tmp_path, monkeypatch):
    ctx, db, reader, writer, repo, scheduler, window = _assemble(tmp_path, monkeypatch)
    try:
        dialog = _open_dialog(window)
        before = reader.get_detail(BID1).base.title
        dialog.title_edit.setText("   ")
        dialog._on_preview()
        # 校验未通过：保存按钮保持禁用，不产生可保存预览。
        assert not dialog.save_btn.isEnabled()
        dialog._on_save()
        # 未预览 / 预览失效路径不受理写回。
        assert dialog.result() != QDialog.DialogCode.Accepted
        assert reader.get_detail(BID1).base.title == before
        assert writer.list_records(BID1) == []
    finally:
        scheduler.stop()
        ctx.close()
