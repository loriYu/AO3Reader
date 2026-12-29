"""D8-7-R1-R1 端到端：真实 TXT 导入 → 详情页编辑入口信号 → 对话框按钮保存 → 重读一致。

与 D8-7 既有测试（``test_ui_meta_edit_loop.py``，seed_sample 预置资料）互补：
本用例不使用 ``seed_sample``、不直接向数据库插入 ``BookRow``，也不在测试里直接
构造 ``EditBookDialog`` 或直接调 ``_on_preview() / _on_save()``。链路为：

1. 既有真实 ``import-books`` 调度链路（``IngestService`` / ``build_import_handler``）
   隔离库落库，取得真实 ``book_id``；
2. 经正常详情入口 ``MainWindow._open_detail`` 打开资料；
3. 点击详情页「编辑信息」按钮，触发 ``detail_page.edit_requested`` 信号，经
   ``MainWindow._on_edit_detail`` 真实创建编辑对话框；
4. 在模态对话框内通过实际「预览」「保存」按钮的 Qt 信号完成预览与写回；
5. 经既有 ``MainWindow._submit_meta_edit`` 回调 + ``LibraryWriter`` 落库；
6. 先退出详情回列表，再重新进入详情，核对界面控件与隔离 SQLite 重读、列表行
   六字段一致；再次退出重进，修改仍存在。

边界：隔离临时目录 + 隔离 SQLite；不连正式库、正式资料目录或云端。断言原始导入
文件字节 / 大小 / 指纹未变，且未触发归档、清洗、版本覆盖或云端任务。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

from sqlalchemy import select  # noqa: E402

from ncm2.config import Ncm2Paths, RUNTIME_TRIAL  # noqa: E402
from ncm2.context import AppContext  # noqa: E402
from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.core.path_guard import PathGuard  # noqa: E402
from ncm2.library.ingest import IngestService, build_import_handler  # noqa: E402
from ncm2.library.ingest.models import STATE_INGESTED  # noqa: E402
from ncm2.library.orm import (  # noqa: E402
    ArchiveEntryRow,
    BookFileRow,
    BookRow,
    BookVersionRow,
    CleanTaskRow,
    DeleteTaskRow,
    UploadTaskRow,
)
from ncm2.library.reader import LibraryReader  # noqa: E402
from ncm2.library.tasks_reader import TaskReader  # noqa: E402
from ncm2.library.writer import LibraryWriter  # noqa: E402
from ncm2.tasks import TaskRepository, TaskScheduler  # noqa: E402
from ncm2.ui.dialogs import EditBookDialog  # noqa: E402
from ncm2.ui.main_window import MainWindow  # noqa: E402
from ncm2.ui.pages.import_page import IMPORT_TASK_TYPE  # noqa: E402

BODY = "正文段落内容，铺陈情节与人物对话。" * 30 + "全文完"
TERMINAL = {"succeeded", "failed"}


@pytest.fixture(scope="session")
def qapp():
    yield QApplication.instance() or QApplication([])


def _assemble(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    # 离线测试不弹模态消息框：warning / information 直返，避免阻塞事件循环。
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    # 测试侧拦截阻塞式 ``QDialog.exec()`` 嵌套事件循环：本会话复用同一 QApplication，
    # 全量套件下前序 UI 测试残留对象与后台调度线程叠加，进入模态嵌套循环会触发段错误。
    # 生产链路保持真实——``edit_requested`` 信号 → ``_on_edit_detail`` 构造对话框 →
    # 按钮 clicked 信号 → ``_submit_meta_edit`` → ``LibraryWriter`` 均未被 mock；
    # 仅去掉阻塞的模态局部事件循环，预览 / 保存处理器仍同步真实执行。
    monkeypatch.setattr(
        EditBookDialog, "exec",
        lambda self: QDialog.DialogCode.Accepted,
    )

    ctx = AppContext(isolated_test=True)
    paths: Ncm2Paths = ctx.paths
    db = ctx.attach_database()
    ctx.attach_protected_entry(db, isolated_test=True)
    entry = ctx.get("entry")

    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    svc = IngestService(db, guard, paths, hash_service=hs)

    reader = LibraryReader(db)
    task_reader = TaskReader(db)
    writer = LibraryWriter(db, entry)
    repo = TaskRepository(db)
    scheduler = TaskScheduler(repo, entry=entry)
    scheduler.register(IMPORT_TASK_TYPE, build_import_handler(svc, repo))
    scheduler.start()

    window = MainWindow(
        reader, task_reader, writer=writer, repo=repo,
        scheduler=scheduler, paths=paths, runtime_mode=RUNTIME_TRIAL,
    )
    return ctx, db, reader, task_reader, writer, repo, scheduler, paths, window


def _wait_terminal(repo: TaskRepository, timeout: float = 3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        tasks = repo.list(task_type=IMPORT_TASK_TYPE)
        if tasks and tasks[0].status in TERMINAL:
            return tasks[0]
        time.sleep(0.01)
    raise AssertionError("导入任务未进入终态")


def _count(db, model) -> int:
    with db.session() as s:
        return len(s.scalars(select(model)).all())


def _fill(dialog: EditBookDialog) -> None:
    dialog.title_edit.setText("贯通闭环书名")
    dialog.author_edit.setText("贯通闭环作者")
    dialog.completion_combo.setCurrentIndex(
        next(i for i in range(dialog.completion_combo.count())
             if dialog.completion_combo.itemData(i) == "未完结")
    )
    dialog.tags_edit.setText("日常、古风")
    dialog.rating_combo.setCurrentIndex(
        next(i for i in range(dialog.rating_combo.count())
             if dialog.rating_combo.itemData(i) == 3)
    )
    dialog.summary_edit.setPlainText("贯通闭环简介。")


def test_import_then_metadata_edit_loop(qapp, tmp_path, monkeypatch):
    ctx, db, reader, task_reader, writer, repo, scheduler, paths, window = _assemble(
        tmp_path, monkeypatch,
    )
    try:
        # 1. 隔离临时目录内真实 TXT 资料，先记录原始字节 / 大小 / 指纹。
        paths.library.mkdir(parents=True, exist_ok=True)
        txt_path: Path = paths.library / "贯通-北山来信.txt"
        original_bytes = BODY.encode("utf-8")
        txt_path.write_bytes(original_bytes)
        original_size = len(original_bytes)
        original_sha = HashService().hash_file(txt_path)

        assert _count(db, BookRow) == 0

        # 2. 经既有真实导入入口提交（不 mock ImportService、不直插 BookRow）。
        window.import_page._submit_import([str(txt_path)])
        task = _wait_terminal(repo)

        # 3. 从真实导入结果取得真实 book_id。
        result = task_reader.get_result(task.task_id)
        assert result is not None
        items = result["detail"].get("results", [])
        ingested = [it for it in items if it.get("state") == STATE_INGESTED]
        assert len(ingested) == 1
        book_id = ingested[0].get("book_id", "")
        assert book_id

        # 导入落库基线：一本书、一条文件身份留痕、一条首版版本留痕。
        assert _count(db, BookRow) == 1
        with db.session() as s:
            file_rows = s.execute(
                select(BookFileRow).where(BookFileRow.book_id == book_id)
            ).scalars().all()
        assert len(file_rows) == 1
        imported_file = file_rows[0]
        assert imported_file.size == original_size
        assert imported_file.sha256 == original_sha
        versions_after_import = _count(db, BookVersionRow)

        # 4. 经正常资料详情入口打开该资料。
        window._open_detail(book_id)
        detail = window._current_detail
        assert detail is not None
        assert detail.base.book_id == book_id

        # 5. 经详情页实际编辑入口触发 edit_requested → _on_edit_detail 真实创建对话框。
        opened: list[EditBookDialog] = []
        errors: list[Exception] = []
        signal_fired: list[int] = []

        # 追加观察槽（不替换既有 _on_edit_detail 连接）：证明点击编辑按钮确实
        # 触发了详情页 edit_requested 信号。
        window.detail_page.edit_requested.connect(lambda: signal_fired.append(1))

        # 点击详情页实际编辑入口：触发 edit_requested → _on_edit_detail 创建对话框。
        window.detail_page.edit_btn.click()

        # 对话框已由主窗真实创建（exec 已被测试侧拦截为非阻塞，此处直接取真实控件）。
        children = window.findChildren(EditBookDialog)
        assert children, "详情页编辑入口未经 edit_requested 创建编辑对话框"
        dialog = children[-1]
        opened.append(dialog)
        # 对话框必须由 MainWindow._on_edit_detail 真实创建，测试不自构。
        assert isinstance(dialog, EditBookDialog)
        assert dialog.parent() is window, "对话框不是由 MainWindow._on_edit_detail 创建"

        try:
            _fill(dialog)
            # 预览走「预览」按钮的 clicked 信号，不直接调 _on_preview()。
            dialog.preview_btn.click()
            assert dialog.preview_list.count() >= 1
            assert dialog.save_btn.isEnabled()
            # 保存走「保存」按钮的 clicked 信号，不直接调 _on_save()。
            dialog.save_btn.click()
        except Exception as exc:  # noqa: BLE001 - 回调内异常回传主流程
            errors.append(exc)

        # 对话框已由主窗真实创建；预览 / 保存均由按钮信号触发。
        assert signal_fired == [1], "详情页 edit_requested 信号未触发"
        assert not errors, f"对话框交互失败: {errors!r}"
        assert dialog.result() == QDialog.DialogCode.Accepted

        # 9. 先退出详情回列表，再重新进入详情，核验界面与重读一致。
        window._back_to_library()
        window._open_detail(book_id)
        detail_reopened = window._current_detail
        detail_view = window.detail_page
        assert detail_reopened.base.book_id == book_id
        # 详情页界面控件已加载保存后的新值。
        assert detail_view.title_label.text() == "贯通闭环书名"
        assert detail_view.author_label.text() == "贯通闭环作者"
        assert "日常" in detail_view.tags_label.text() and "古代" in detail_view.tags_label.text()
        assert detail_view.summary_label.text() == "贯通闭环简介。"
        window.library_page.refresh()

        # 7. 重新从隔离 SQLite 读取，六字段均正确。
        reopened = reader.get_detail(book_id)
        _, rows = reader.list_page()
        row = next(r for r in rows if r.book_id == book_id)

        assert reopened.base.title == row.title == "贯通闭环书名"
        assert reopened.base.author == row.author == "贯通闭环作者"
        assert reopened.base.completion == row.completion == "未完结"
        assert reopened.base.rating == row.rating == 3
        assert row.tag_text == "日常、古代"
        assert reopened.summary == "贯通闭环简介。"

        # 再次退出详情后重新进入，修改仍然存在。
        window._back_to_library()
        window._open_detail(book_id)
        reopened_again = reader.get_detail(book_id)
        assert reopened_again.base.title == "贯通闭环书名"
        assert reopened_again.base.author == "贯通闭环作者"
        assert reopened_again.base.completion == "未完结"
        assert reopened_again.base.rating == 3
        assert reopened_again.summary == "贯通闭环简介。"

        # 8. 原始导入文件仍存在且字节未变，指纹 / 大小与导入留痕一致。
        assert txt_path.exists()
        disk_bytes = txt_path.read_bytes()
        assert disk_bytes == original_bytes
        assert HashService().hash_file(txt_path) == original_sha
        assert imported_file.size == original_size
        assert imported_file.sha256 == original_sha

        # 9. 未触发归档、清洗、版本覆盖或云端任务。
        assert _count(db, BookVersionRow) == versions_after_import
        assert _count(db, ArchiveEntryRow) == 0
        assert _count(db, CleanTaskRow) == 0
        assert _count(db, UploadTaskRow) == 0
        assert _count(db, DeleteTaskRow) == 0

        # 写回留痕一条，状态成功。
        records = writer.list_records(book_id)
        assert len(records) == 1 and records[0].status == "ok"
    finally:
        scheduler.stop()
        ctx.close()
