"""D8-8 资料列表区间筛选隔离测试：区间解析语法 + 界面四维度区间命中 + 非法输入 fail-closed。

offscreen 平台构造控件；隔离 SQLite + 临时目录；不连接正式库 / 正式资料目录 / 云端。
本批只做只读筛选展示，不触发 Writer 写回、不改任何元数据。
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from ncm2.core.ui_state import UiStateStore
from ncm2.db.database import Database
from ncm2.library.orm import BookFileRow, BookRow, BookVersionRow
from ncm2.library.range_filter import parse_range
from ncm2.library.reader import BookQuery, LibraryReader
from ncm2.ui.pages.library_page import LibraryPage


# ---- 纯解析：对齐 NCM1 v0.4.207 列区间语法 ----


def test_parse_single_value():
    assert parse_range("1000") == (1000, 1000)


def test_parse_closed_range():
    assert parse_range("1000-5000") == (1000, 5000)


def test_parse_bounds_operators():
    assert parse_range(">=100") == (100, None)
    assert parse_range("<=500") == (None, 500)
    # 非计数维度之外的严格不等号：NCM1 口径为非单位时 ±1。
    assert parse_range(">100") == (101, None)
    assert parse_range("<500") == (None, 499)


def test_parse_size_units():
    assert parse_range("1.5MB", size_unit=True) == (1572864, 1572864)
    assert parse_range(">=500KB", size_unit=True) == (512000, None)
    assert parse_range("2GB", size_unit=True) == (2 * 1024 ** 3, 2 * 1024 ** 3)


def test_parse_counter_rejects_unit_suffix():
    # 字数 / 章节 / 版本为计数维度，误带单位应解析失败，不伪造数值。
    assert parse_range("500KB", size_unit=False) == (None, None)


def test_parse_swaps_inverted_bounds():
    assert parse_range("999-10") == (10, 999)


def test_parse_invalid_and_empty():
    assert parse_range("abc") == (None, None)
    assert parse_range("") == (None, None)
    assert parse_range("   ") == (None, None)
    assert parse_range("1,000") == (1000, 1000)


def test_parse_partial_closed_range_invalid():
    # 闭区间两端必须都成功解析；任一端失败整体无效，不出单边边界。
    for bad in ("10-abc", "abc-10", "10-", "-10", "10-20-30"):
        assert parse_range(bad) == (None, None), bad
        assert parse_range(bad, size_unit=True) == (None, None), bad


def test_parse_size_strict_inequality_no_offset():
    # 对照 NCM1：大小维度（unit=True）严格不等号不做 ±1，仅计数维度偏移。
    assert parse_range(">1KB", size_unit=True) == (1024, None)
    assert parse_range("<1KB", size_unit=True) == (None, 1024)
    # 计数维度保持 NCM1 口径 ±1。
    assert parse_range(">100") == (101, None)
    assert parse_range("<100") == (None, 99)


# ---- 界面装配与命中 ----


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


def _seed(db: Database) -> None:
    now = datetime.now(timezone.utc)
    rows = [
        # bid, title, author, completion, rating, chars, size, chapters, versions
        ("b1", "河上月色", "林晚照", "已完结", 3, 320, 2048, 12, 1),
        ("b2", "北岸来信", "沈既明", "未完结", 2, 120, 1800, 3, 1),
        ("b3", "孤本三版", "佚名", "未完结", 1, 2000, 51200, 30, 3),
    ]
    with db.session() as s:
        for bid, title, author, comp, rating, chars, size, chapters, versions in rows:
            s.add(BookRow(
                book_id=bid, title=title, author=author, sort_title=title,
                sort_author=author, summary="", tags="[]", completion=comp,
                rating=rating, source_platform="长佩", body_cleaned=False,
                confirmed=False, needs_confirm=False, title_flagged=False,
                author_pending=False, created_at=now, updated_at=now,
            ))
            for v in range(versions):
                vid = f"{bid}-v{v + 1}"
                status = "current" if v == 0 else "old"
                s.add(BookVersionRow(
                    version_id=vid, book_id=bid, source_path=f"/Library/{title}.txt",
                    sha256=f"{vid}", size=size, chars=chars,
                    chapter_count=chapters, status=status, original_name=f"{title}.txt",
                ))
            s.add(BookFileRow(
                file_id=f"f-{bid}", book_id=bid, source_path=f"/Library/{title}.txt",
                sha256=f"{bid}-v1", original_name=f"{title}.txt",
                chars=chars, chapter_count=chapters, size=size,
            ))


@pytest.fixture()
def assembled(tmp_path: Path, qapp):
    db = Database(tmp_path / "d88.db")
    db.create_all()
    _seed(db)
    reader = LibraryReader(db)
    store = UiStateStore(tmp_path / "ui_state.json")
    page = LibraryPage(reader, state_store=store)
    yield db, reader, store, page
    db.close()


def _titles(page: LibraryPage) -> list[str]:
    return [page.table.item(r, 0).text() for r in range(page.table.rowCount())]


def test_chars_min_filter(assembled):
    _, _, _, page = assembled
    page.chars_edit.setText(">=200")
    page.refresh()
    assert set(_titles(page)) == {"河上月色", "孤本三版"}


def test_size_range_with_unit(assembled):
    _, _, _, page = assembled
    page.size_edit.setText("1KB-2KB")
    page.refresh()
    assert set(_titles(page)) == {"河上月色", "北岸来信"}


def test_chapters_max_filter(assembled):
    _, _, _, page = assembled
    page.chapters_edit.setText("<5")
    page.refresh()
    assert set(_titles(page)) == {"北岸来信"}


def test_seq_min_filter(assembled):
    _, _, _, page = assembled
    page.seq_edit.setText(">=2")
    page.refresh()
    assert set(_titles(page)) == {"孤本三版"}


def test_seq_strips_version_prefix(assembled):
    _, _, _, page = assembled
    # 对齐 NCM1 版本列：允许带 v/V 前缀，解析前剥离。
    page.seq_edit.setText("v>=2")
    page.refresh()
    assert set(_titles(page)) == {"孤本三版"}


def test_combined_ranges(assembled):
    _, _, _, page = assembled
    page.chars_edit.setText(">=200")
    page.chapters_edit.setText(">=10")
    page.refresh()
    assert set(_titles(page)) == {"河上月色", "孤本三版"}


def test_invalid_range_is_failing_closed(assembled):
    _, _, _, page = assembled
    page.chars_edit.setText("abc")
    page.refresh()
    # 不可识别的条件不套用：三条全部保留，不伪造区间结果。
    assert len(_titles(page)) == 3
    assert "字数" in page._invalid_ranges
    q = page._build_query()
    assert q.chars_min is None and q.chars_max is None


def test_invalid_closed_range_no_single_side_bound(assembled):
    _, _, _, page = assembled
    cases = [
        ("chars_edit", "10-abc", "字数", "chars_min", "chars_max"),
        ("size_edit", "abc-10", "大小", "size_min", "size_max"),
        ("chapters_edit", "10-", "章节", "chapters_min", "chapters_max"),
        ("seq_edit", "-10", "版本", "seq_min", "seq_max"),
    ]
    for edit_name, text, label, low_field, high_field in cases:
        getattr(page, edit_name).setText(text)
        page.refresh()
        q = page._build_query()
        assert getattr(q, low_field) is None, (edit_name, low_field)
        assert getattr(q, high_field) is None, (edit_name, high_field)
        assert label in page._invalid_ranges, edit_name
        # 不残留上一个用例的输入：逐条清空后再进下一条。
        getattr(page, edit_name).setText("")


def test_invalid_range_keeps_legal_filter(assembled):
    _, _, _, page = assembled
    # 非法闭区间不套用；其余合法筛选条件照常生效。
    page.chars_edit.setText("10-abc")
    page.chapters_edit.setText(">=10")
    page.refresh()
    q = page._build_query()
    assert q.chars_min is None and q.chars_max is None
    assert q.chapters_min == 10 and q.chapters_max is None
    assert set(_titles(page)) == {"河上月色", "孤本三版"}
    assert "字数" in page._invalid_ranges
    assert "章节" not in page._invalid_ranges


def test_query_bounds_wired(assembled):
    _, _, _, page = assembled
    page.chars_edit.setText("100-300")
    page.size_edit.setText(">=1KB")
    page.refresh()
    q = page._build_query()
    assert q.chars_min == 100 and q.chars_max == 300
    assert q.size_min == 1024 and q.size_max is None
    assert q.chapters_min is None and q.chapters_max is None
    assert q.seq_min is None and q.seq_max is None


def test_read_only_does_not_mutate_database(assembled):
    _, reader, _, page = assembled
    page.chars_edit.setText(">=200")
    page.refresh()
    # 重新从隔离库读取，台账条目与字段保持不变（只读筛选不触发写回）。
    total, books = reader.list_page(BookQuery())
    assert total == 3
    by_id = {b.book_id: b for b in books}
    assert by_id["b1"].chars == 320
    assert by_id["b3"].chapters == 30
