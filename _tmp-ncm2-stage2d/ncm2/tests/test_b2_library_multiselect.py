"""B2-b 资料列表多选隔离测试（offscreen，不连正式库 / 云端）。

首列勾选列 + 多选结果走既有批量写回信号；未勾选时回退当前行。
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from ncm2.db.database import Database
from ncm2.library.orm import BookRow
from ncm2.library.reader import LibraryReader
from ncm2.ui.pages.library_page import LibraryPage

_ROLE_BOOK_ID = Qt.UserRole + 1


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


def _seed(db: Database) -> None:
    now = datetime.now(timezone.utc)
    with db.session() as s:
        for bid, title, author in (("b1", "河上月色", "林晚照"), ("b2", "北岸来信", "沈既明"), ("b3", "孤本", "")):
            s.add(BookRow(
                book_id=bid, title=title, author=author, sort_title=title,
                sort_author=author, summary="", tags="[]", completion="未完结",
                rating=0, source_platform="", body_cleaned=False,
                confirmed=False, needs_confirm=False, title_flagged=False,
                author_pending=False, created_at=now, updated_at=now,
            ))


def _row_by_id(page: LibraryPage, book_id: str) -> int:
    for row in range(page.table.rowCount()):
        if page.table.item(row, 0).data(_ROLE_BOOK_ID) == book_id:
            return row
    raise AssertionError(f"未找到 {book_id}")


def test_checkboxes_unchecked_by_default(qapp, tmp_path: Path):
    db = Database(tmp_path / "m.db")
    db.create_all()
    _seed(db)
    page = LibraryPage(LibraryReader(db))
    try:
        assert page.table.rowCount() == 3
        assert page._checked_ids() == []
    finally:
        db.close()


def test_multi_select_emits_checked_ids(qapp, tmp_path: Path):
    db = Database(tmp_path / "m.db")
    db.create_all()
    _seed(db)
    page = LibraryPage(LibraryReader(db))
    emitted: list[list[str]] = []
    page.batch_requested.connect(lambda ids: emitted.append(ids))
    try:
        for bid in ("b1", "b3"):
            page.table.item(_row_by_id(page, bid), 0).setCheckState(Qt.Checked)
        assert set(page._checked_ids()) == {"b1", "b3"}

        page._on_batch()
        assert set(emitted[0]) == {"b1", "b3"}
    finally:
        db.close()


def test_batch_falls_back_to_current_row(qapp, tmp_path: Path):
    db = Database(tmp_path / "m.db")
    db.create_all()
    _seed(db)
    page = LibraryPage(LibraryReader(db))
    emitted: list[list[str]] = []
    page.batch_requested.connect(lambda ids: emitted.append(ids))
    try:
        page.table.setCurrentCell(_row_by_id(page, "b2"), 0)
        page._on_batch()
        assert emitted == [["b2"]]
    finally:
        db.close()


def _page(qapp, tmp_path: Path):
    db = Database(tmp_path / "m.db")
    db.create_all()
    _seed(db)
    return db, LibraryPage(LibraryReader(db))


def test_checkbox_click_does_not_open_detail(qapp, tmp_path: Path):
    db, page = _page(qapp, tmp_path)
    opened: list[str] = []
    page.book_selected.connect(lambda bid: opened.append(bid))
    try:
        row = _row_by_id(page, "b1")
        item = page.table.item(row, 0)
        # 模拟点击首列复选框：只走 itemClicked 处理链路，不打开详情。
        page._on_item_clicked(item)
        assert opened == []
    finally:
        db.close()


def test_content_column_click_opens_detail(qapp, tmp_path: Path):
    db, page = _page(qapp, tmp_path)
    opened: list[str] = []
    page.book_selected.connect(lambda bid: opened.append(bid))
    try:
        row = _row_by_id(page, "b1")
        # 名称列（col 1 为来源列，取任意非首列内容格）。
        item = page.table.item(row, 1)
        page._on_item_clicked(item)
        assert opened == ["b1"]
    finally:
        db.close()


def test_checks_preserved_after_focus_switch(qapp, tmp_path: Path):
    db, page = _page(qapp, tmp_path)
    try:
        for bid in ("b1", "b3"):
            page.table.item(_row_by_id(page, bid), 0).setCheckState(Qt.Checked)
        # 切换焦点到 b2 行，已勾选项不得丢失。
        page.table.setCurrentCell(_row_by_id(page, "b2"), 0)
        assert set(page._checked_ids()) == {"b1", "b3"}
    finally:
        db.close()


def test_batch_submits_real_checked_set(qapp, tmp_path: Path):
    db, page = _page(qapp, tmp_path)
    emitted: list[list[str]] = []
    page.batch_requested.connect(lambda ids: emitted.append(ids))
    try:
        for bid in ("b1", "b3"):
            page.table.item(_row_by_id(page, bid), 0).setCheckState(Qt.Checked)
        page._on_batch()
        assert len(emitted) == 1
        assert set(emitted[0]) == {"b1", "b3"}
    finally:
        db.close()
