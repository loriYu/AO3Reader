"""D8-7-R1 端到端：真实 TXT 导入 → 详情入口 → 元数据编辑保存 → 重读一致。

与 D8-7 既有测试（``test_ui_meta_edit_loop.py``，seed_sample 预置资料）互补：
本用例不使用 ``seed_sample``、不直接向数据库插入 ``BookRow``，而是走既有真实
``import-books`` 调度链路（``IngestService`` / ``build_import_handler``）完成
隔离库落库，再经既有 ``EditBookDialog`` + ``MainWindow._submit_meta_edit`` 回调与
``LibraryWriter`` 保存六字段，最后重新从隔离 SQLite 读取并核对列表 / 详情一致。

边界：隔离临时目录 + 隔离 SQLite；不连正式库、正式资料目录或云端。断言原始导入
文件字节未变，且未触发归档、清洗、版本覆盖或云端任务。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

from sqlalchemy import select  # noqa: E402

from ncm2.config import Ncm2Paths  # noqa: E402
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

    ctx = AppContext()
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
        scheduler=scheduler, paths=paths,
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

        # 5. 既有 EditBookDialog 修改六字段。
        dialog = EditBookDialog(
            window._writer, detail, window,
            on_save=window._submit_meta_edit, presentation=window._pres,
        )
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

        dialog._on_preview()
        assert dialog.preview_list.count() >= 1
        assert dialog.save_btn.isEnabled()

        # 6. 经既有 MainWindow 回调 + LibraryWriter 保存。
        dialog._on_save()
        assert dialog.result() == QDialog.DialogCode.Accepted

        # 对齐保存成功后的刷新：重开详情 + 列表刷新。
        window._open_detail(book_id)
        window.library_page.refresh()

        # 7. 重新从隔离 SQLite 读取，六字段均正确。
        reopened = reader.get_detail(book_id)
        _, rows = reader.list_page()
        row = next(r for r in rows if r.book_id == book_id)

        assert reopened.base.title == row.title == "贯通闭环书名"
        assert reopened.base.author == row.author == "贯通闭环作者"
        assert reopened.base.completion == row.completion == "未完结"
        assert reopened.base.rating == row.rating == 3
        assert row.tag_text == "日常、古风"
        assert reopened.summary == "贯通闭环简介。"

        # 退出详情后再读一次，修改仍存在。
        reopened_again = reader.get_detail(book_id)
        assert reopened_again.base.title == "贯通闭环书名"
        assert reopened_again.base.author == "贯通闭环作者"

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
