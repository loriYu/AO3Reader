"""分级打星与已去广告标记单测：人工改星、清除评星、清洗留痕、回收站跳过。"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.db.models import Book  # noqa: E402
from novelcloud.db.session import Database  # noqa: E402
from novelcloud.modules.library import LibraryService  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402


@pytest.fixture()
def lib(tmp_path):
    db = Database(tmp_path / "library.db")
    db.create_all()
    service = LibraryService(db, RuleStore(tmp_path / "rules.json"))
    yield service
    db.close()


def _add(lib: LibraryService, title: str = "刑侦档案") -> str:
    with lib.db.session() as s:
        book = Book(title=title, author="某作者", completion="已完结", confirmed=True)
        s.add(book)
        s.flush()
        return book.book_id


def _row(lib: LibraryService, book_id: str) -> dict:
    rows = [r for r in lib.list_books() if r["book_id"] == book_id]
    assert rows
    return rows[0]


def test_set_rating_bulk_updates_and_clears_reason(lib):
    a, b = _add(lib, "甲"), _add(lib, "乙")
    with lib.db.session() as s:
        for bid in (a, b):
            s.get(Book, bid).rating_reason = "程序铺底：两星普通"
    done = lib.set_rating([a, b], 3)
    assert done == 2
    for bid in (a, b):
        row = _row(lib, bid)
        assert row["rating"] == 3
        assert row["rating_reason"] == ""


def test_set_rating_clear(lib):
    a = _add(lib)
    lib.set_rating([a], 3)
    assert lib.set_rating([a], 0) == 1
    assert _row(lib, a)["rating"] == 0


def test_set_rating_rejects_pending_delete_grade(lib):
    """1=待删是程序判定档，人工改星会被规范化清除，不能手工打上。"""
    a = _add(lib)
    lib.set_rating([a], 2)
    lib.set_rating([a], 1)
    assert _row(lib, a)["rating"] == 0


def test_set_rating_on_trashed_book_is_noop(lib):
    a = _add(lib)
    with lib.db.session() as s:
        s.get(Book, a).deleted_at = datetime(2026, 11, 24)
    assert lib.set_rating([a], 3) == 0
    with lib.db.session() as s:
        assert s.get(Book, a).rating == 0


def test_mark_body_cleaned_sets_flag(lib):
    a = _add(lib)
    lib.mark_body_cleaned(a)
    row = _row(lib, a)
    assert row["body_cleaned"] is True
    with lib.db.session() as s:
        assert s.get(Book, a).body_cleaned_at is not None


def test_mark_body_cleaned_trashed_is_noop(lib):
    a = _add(lib)
    with lib.db.session() as s:
        s.get(Book, a).deleted_at = datetime(2026, 11, 24)
    lib.mark_body_cleaned(a)
    with lib.db.session() as s:
        assert s.get(Book, a).body_cleaned is False
