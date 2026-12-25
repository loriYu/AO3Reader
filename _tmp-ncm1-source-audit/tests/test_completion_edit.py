"""完结状态可以在书库里改（以前只能在导入时定一次）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.db.session import Database  # noqa: E402
from novelcloud.modules.library import LibraryService, prune_confirm_reason  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402


@pytest.fixture()
def lib(tmp_path):
    db = Database(tmp_path / "library.db")
    db.create_all()
    service = LibraryService(db, RuleStore(tmp_path / "rules.json"))
    yield service
    db.close()


def _add(lib: LibraryService, title: str = "刑侦档案", author: str = "清韵小尸", completion: str = "未完结") -> str:
    from novelcloud.db.models import Book

    with lib.db.session() as s:
        book = Book(title=title, author=author, completion=completion, confirmed=True)
        s.add(book)
        s.flush()
        book_id = book.book_id
    return book_id


def test_set_completion_updates_record(lib):
    book_id = _add(lib)
    assert lib.set_completion(book_id, "已完结") is True
    rows = [r for r in lib.list_books() if r["book_id"] == book_id]
    assert rows and rows[0]["completion"] == "已完结"


def test_set_completion_on_trashed_book_is_noop(lib):
    from datetime import datetime

    from novelcloud.db.models import Book

    book_id = _add(lib)
    with lib.db.session() as s:
        book = s.get(Book, book_id)
        book.deleted_at = datetime(2026, 11, 24)
    assert lib.set_completion(book_id, "已完结") is False


def test_prune_reason_keeps_unrelated_problems():
    reason = "作者缺失（允许留空，不猜测）；完结状态冲突：文件名「已完结」/ 压缩包名「未完结」"
    assert prune_confirm_reason(reason, "书名", "作者") == "完结状态冲突：文件名「已完结」/ 压缩包名「未完结」"
