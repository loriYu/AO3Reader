"""D8-2 资料管理页 UI 隔离测试：表格展示、筛选、列管理持久化、穿透与空状态。

offscreen 平台构造控件，不 show 真实事件循环；不连接正式库 / 云盘。
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from ncm2.core.ui_state import UiStateStore
from ncm2.db.database import Database
from ncm2.library.orm import (
    BookFileRow,
    BookRow,
    BookVersionRow,
    RemoteIdentityLinkRow,
)
from ncm2.library.reader import LibraryReader
from ncm2.ui.pages.library_page import _COLUMN_KEYS, LibraryPage


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


def _seed(db: Database) -> None:
    now = datetime.now(timezone.utc)
    with db.session() as s:
        rows = [
            ("b1", "河上月色", "林晚照", "已完结", 3, "长佩", '[{"g":"题材","t":"日常"}]', True),
            ("b2", "北岸来信", "沈既明", "未完结", 2, "废文", '[{"g":"题材","t":"残篇"}]', False),
            ("b3", "孤本", "", "未完结", 1, "海棠", "[]", False),
        ]
        for bid, title, author, comp, rating, platform, tags, cleaned in rows:
            s.add(BookRow(
                book_id=bid, title=title, author=author, sort_title=title,
                sort_author=author, summary="", tags=tags, completion=comp,
                rating=rating, source_platform=platform, body_cleaned=cleaned,
                confirmed=False, needs_confirm=False, title_flagged=False,
                author_pending=False, created_at=now, updated_at=now,
            ))
        s.add(BookVersionRow(version_id="v1", book_id="b1", source_path="/Library/月色.txt",
                             sha256="s1", size=2048, chars=320, chapter_count=12,
                             status="current", original_name="月色.txt"))
        s.add(BookVersionRow(version_id="v2", book_id="b2", source_path="/Library/来信.epub",
                             sha256="s2", size=1800, chars=120, chapter_count=3,
                             status="current", original_name="来信.epub"))
        s.add(BookFileRow(file_id="f1", book_id="b1", source_path="/Library/月色.txt",
                          sha256="s1", size=2048, original_name="月色.txt",
                          chars=320, chapter_count=12))
        s.add(RemoteIdentityLinkRow(link_id="l1", book_id="b1", backend="lansod",
                                    object_key="b1", fingerprint="",
                                    fingerprint_algorithm="sha256", link_state="matched"))


@pytest.fixture()
def assembled(tmp_path: Path, qapp):
    db = Database(tmp_path / "d82.db")
    db.create_all()
    _seed(db)
    reader = LibraryReader(db)
    store = UiStateStore(tmp_path / "ui_state.json")
    page = LibraryPage(reader, state_store=store)
    yield db, reader, store, page
    db.close()


def test_table_has_thirteen_columns(assembled):
    _, _, _, page = assembled
    assert page.table.columnCount() == 13
    assert [page.table.horizontalHeaderItem(c).text() for c in range(13)] == [
        "名称", "来源", "完成状态", "分类", "字符数", "文件大小", "版本", "条目数",
        "同步状态", "导入日期", "格式", "星级", "已清理",
    ]


def test_table_renders_real_rows(assembled):
    _, _, _, page = assembled
    assert page.table.rowCount() == 3
    by_title = {page.table.item(r, 0).text(): r for r in range(page.table.rowCount())}
    # 河上月色 / 林晚照 / 已完结 / 日常 / 320 / 版本 1 / 已关联 / txt
    first = [page.table.item(by_title["河上月色"], c).text() for c in range(13)]
    assert first[0] == "河上月色"
    assert first[1] == "林晚照"
    assert first[2] == "已完结"
    assert "日常" in first[3]
    assert first[4] == "320"
    assert first[6] == "1"
    assert first[7] == "12"
    assert first[8] == "已关联"
    assert first[10] == "txt"
    # 孤本无版本 / 关联：同步状态未知，不伪造格式。
    third = [page.table.item(by_title["孤本"], c).text() for c in range(13)]
    assert third[8] == "未知"
    assert third[10] == "—"


def test_keyword_filter_updates_table(assembled):
    _, _, _, page = assembled
    page.search_edit.setText("月色")
    page.refresh()
    assert page.table.rowCount() == 1
    assert page.table.item(0, 0).text() == "河上月色"
    page.search_edit.setText("")
    page.refresh()
    assert page.table.rowCount() == 3


def test_completion_filter(assembled):
    _, _, _, page = assembled
    page.completion_combo.setCurrentIndex(1)  # 已完结
    page.refresh()
    assert [page.table.item(r, 0).text() for r in range(page.table.rowCount())] == ["河上月色"]


def test_column_hidden_persisted_and_restored(assembled, tmp_path: Path):
    _, reader, store, page = assembled
    # 隐藏“格式”列（key 在第 10 位）。
    format_idx = _COLUMN_KEYS.index("file_format")
    page.table.setColumnHidden(format_idx, True)
    page._persist_column_layout()
    saved = store.get("library_columns")
    assert "file_format" in saved["hidden"]

    # 新实例（模拟重启）从同一存储恢复隐藏。
    fresh = LibraryPage(reader, state_store=UiStateStore(tmp_path / "ui_state.json"))
    assert fresh.table.isColumnHidden(format_idx) is True
    assert fresh.table.isColumnHidden(0) is False


def test_column_width_persisted(assembled, tmp_path: Path):
    _, reader, store, page = assembled
    page.table.setColumnWidth(0, 140)
    page._persist_column_layout()
    saved = store.get("library_columns")
    assert saved["widths"]["title"] == 140

    fresh = LibraryPage(reader, state_store=UiStateStore(tmp_path / "ui_state.json"))
    assert fresh.table.columnWidth(0) == 140


def test_column_order_persisted(assembled, tmp_path: Path):
    _, reader, store, page = assembled
    header = page.table.horizontalHeader()
    # 把第 2 列（完成状态）移到第 0 位。
    header.moveSection(2, 0)
    page._persist_column_layout()
    saved = store.get("library_columns")
    assert saved["order"][0] == "completion"

    fresh = LibraryPage(reader, state_store=UiStateStore(tmp_path / "ui_state.json"))
    fh = fresh.table.horizontalHeader()
    logical0 = fh.logicalIndexAt(0)
    assert fresh.table.horizontalHeaderItem(logical0).text() == "完成状态"


def test_apply_filters_penetration(assembled):
    _, _, _, page = assembled
    page.apply_filters({"completion": "已完结", "rating": 3})
    assert page.table.rowCount() == 1
    assert page.table.item(0, 0).text() == "河上月色"


def test_empty_library_state(tmp_path: Path, qapp):
    db = Database(tmp_path / "empty.db")
    db.create_all()
    reader = LibraryReader(db)
    page = LibraryPage(reader, state_store=UiStateStore(tmp_path / "s.json"))
    assert page.table.rowCount() == 0
    assert "共 0 条" in page.stat_label.text()
    db.close()


def test_open_library_with_filters_via_window(tmp_path: Path, qapp, monkeypatch):
    from ncm2.context import AppContext
    from ncm2.ui.main_window import MainWindow

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext()
    db = ctx.attach_database()
    _seed(db)
    reader = LibraryReader(db)
    window = MainWindow(reader, None, state_store=UiStateStore(tmp_path / "s.json"))
    window.open_library_with_filters({"completion": "未完结"})
    assert window.page_index() == 0
    assert window.library_page.table.rowCount() == 2
    ctx.close()


def _chip(page, label: str):
    for chip in page._stat_chips:
        if chip.text().startswith(label):
            return chip
    return None


def test_stat_strip_chips_come_from_real_statistics(assembled):
    _, _, _, page = assembled
    texts = [c.text() for c in page._stat_chips]
    assert "全部  3" in texts
    assert "已完结  1" in texts
    assert "未完结  2" in texts
    # 来源维度来自真实查询；长佩 / 废文 / 海棠 各一本。
    assert any("长佩" in t for t in texts)
    assert any("废文" in t for t in texts)
    assert any("海棠" in t for t in texts)


def test_click_completion_chip_filters_list(assembled):
    _, _, _, page = assembled
    chip = _chip(page, "已完结")
    assert chip is not None
    chip.click()
    assert page.table.rowCount() == 1
    assert page.table.item(0, 0).text() == "河上月色"


def test_click_source_chip_filters_list(assembled):
    _, _, _, page = assembled
    chip = _chip(page, "废文")
    assert chip is not None
    chip.click()
    assert page.table.rowCount() == 1
    assert page.table.item(0, 0).text() == "北岸来信"


def test_stat_strip_consistent_after_refresh(assembled):
    _, _, _, page = assembled
    before = [c.text() for c in page._stat_chips]
    page.refresh()
    after = [c.text() for c in page._stat_chips]
    assert before == after
    # 刷新后统计总数仍与库内一致。
    assert "全部  3" in after


def test_empty_stat_strip_shows_zero(tmp_path: Path, qapp):
    db = Database(tmp_path / "empty.db")
    db.create_all()
    reader = LibraryReader(db)
    page = LibraryPage(reader, state_store=UiStateStore(tmp_path / "s.json"))
    assert "全部  0" in [c.text() for c in page._stat_chips]
    db.close()


def test_click_unknown_completion_chip_filters_list(tmp_path: Path, qapp):
    db = Database(tmp_path / "unk.db")
    db.create_all()
    now = datetime.now(timezone.utc)
    with db.session() as s:
        s.add(BookRow(
            book_id="u1", title="未知本", author="", sort_title="未知本",
            sort_author="", summary="", tags="[]", completion="未知", rating=0,
            source_platform="", body_cleaned=False, confirmed=False, needs_confirm=False,
            title_flagged=False, author_pending=False, created_at=now, updated_at=now,
        ))
    reader = LibraryReader(db)
    page = LibraryPage(reader, state_store=UiStateStore(tmp_path / "s.json"))
    chip = _chip(page, "未知")
    assert chip is not None
    assert "未知  1" in chip.text()
    chip.click()
    assert page.table.rowCount() == 1
    assert page.table.item(0, 0).text() == "未知本"
    db.close()
