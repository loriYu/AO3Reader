"""批次 A UI offscreen 测试：主窗口 / 导航 / 列表 / 详情 / 任务页 / 空与异常兜底。

不启动真实事件循环；offscreen 平台下构造控件并断言交互结果。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from ncm2.context import AppContext  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library.reader import LibraryReader  # noqa: E402
from ncm2.library.seed import count_books, seed_sample  # noqa: E402
from ncm2.library.tasks_reader import TaskReader  # noqa: E402
from ncm2.ui.main_window import MainWindow  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture()
def assembled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext()
    db = ctx.attach_database()
    seed_sample(db)
    readers = (LibraryReader(db), TaskReader(db))
    window = MainWindow(readers[0], readers[1])
    yield ctx, db, readers, window
    ctx.close()


def test_window_starts_with_navigation(assembled, qapp):
    _, _, _, window = assembled
    assert window.isVisible() is False  # 未 show；控件已构造
    # 资料 / 导入 / 规则诊断 / 内置规则 / 任务中心（待整理、归档、操作记录在本形态未装配）
    assert window.nav.count() == 5
    assert window.page_index() == 0  # 默认资料页


def test_navigation_switches_pages(assembled, qapp):
    _, _, _, window = assembled
    window.nav.setCurrentRow(4)  # 任务中心
    assert window.page_index() == window.stack.indexOf(window.tasks_page)
    window.nav.setCurrentRow(1)  # 导入
    assert window.import_page is not None
    window.nav.setCurrentRow(0)  # 资料
    assert window.page_index() == 0


def test_list_shows_seeded_rows_and_search(assembled, qapp):
    _, _, _, window = assembled
    page = window.library_page
    assert page.table.rowCount() == 6
    page.search_edit.setText("月色")
    page.refresh()
    assert page.table.rowCount() == 1
    page.search_edit.setText("")
    page.refresh()
    assert page.table.rowCount() == 6


def test_open_detail_and_back(assembled, qapp):
    _, _, readers, window = assembled
    page = window.library_page
    item = page.table.item(0, 0)
    from PySide6.QtCore import Qt
    book_id = item.data(Qt.UserRole + 1)
    window._open_detail(book_id)
    assert window.page_index() == 1
    assert window.detail_page.title_label.text()
    window._back_to_library()
    assert window.page_index() == 0


def test_tasks_table_read_only(assembled, qapp):
    _, _, _, window = assembled
    tasks = window.tasks_page
    assert tasks.table.rowCount() == 0
    # 表格禁止编辑
    from PySide6.QtWidgets import QTableWidget
    assert tasks.table.editTriggers() == QTableWidget.NoEditTriggers


def test_empty_library_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, qapp):
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext()
    db = ctx.attach_database()
    window = MainWindow(LibraryReader(db), TaskReader(db))
    page = window.library_page
    assert page.table.rowCount() == 0
    assert "共 0 条" in page.stat_label.text()
    window.detail_page.load_detail(None)
    assert window.detail_page.title_label.text() == "未找到对应资料"
    ctx.close()


def test_reader_failure_does_not_crash(assembled, qapp, monkeypatch: pytest.MonkeyPatch):
    _, _, _, window = assembled
    page = window.library_page

    def boom(_query=None):
        raise RuntimeError("模拟读取失败")

    monkeypatch.setattr(page._reader, "list_page", boom)
    page.refresh()
    assert page.table.rowCount() == 0
    assert "读取资料失败" in page.stat_label.text()


def test_ui_refresh_does_not_write_database(assembled, qapp):
    _, db, _, window = assembled
    before = count_books(db)
    window.library_page.refresh()
    window.tasks_page.refresh()
    after = count_books(db)
    assert before == after == 6
