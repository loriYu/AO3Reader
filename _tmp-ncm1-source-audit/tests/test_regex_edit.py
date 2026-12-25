"""书库批量正则清理：只改选中的书，先校验正则，改不动就报错/跳过。"""
from __future__ import annotations

import sys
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


def _add(lib: LibraryService, title: str, author: str = "某人") -> str:
    with lib.db.session() as s:
        book = Book(title=title, author=author, completion="已完结", confirmed=True)
        s.add(book)
        s.flush()
        return book.book_id


def _get(lib: LibraryService, book_id: str) -> tuple[str, str]:
    with lib.db.session() as s:
        book = s.get(Book, book_id)
        return book.title, book.author


def test_regex_removes_matched_text_from_selected_titles(lib):
    a = _add(lib, "推荐GV巨星拍摄日志")
    b = _add(lib, "推荐继子的人妻", "霜泽--")
    c = _add(lib, "不推荐但没选中")
    result = lib.regex_edit_books([a, b], "推荐", "", target="title", rename=False)
    assert result["changed"] == 2
    assert _get(lib, a)[0] == "GV巨星拍摄日志"
    assert _get(lib, b)[0] == "继子的人妻"
    assert _get(lib, c)[0] == "不推荐但没选中"


def test_regex_can_clean_author_and_keeps_other_fields(lib):
    book_id = _add(lib, "满城落灯辉", "霜泽--")
    result = lib.regex_edit_books([book_id], r"-+$", "", target="author", rename=False)
    assert result["changed"] == 1
    assert _get(lib, book_id) == ("满城落灯辉", "霜泽")


def test_total_rules_clean_title_without_manual_pattern(lib):
    book_id = _add(lib, "8万收藏 + 恋爱游戏【娱乐圈】")
    result = lib.regex_edit_books(
        [book_id], "", "", target="title", rename=False, use_rules=True,
    )
    assert result["changed"] == 1
    assert _get(lib, book_id)[0] == "恋爱游戏"


def test_regex_invalid_pattern_does_not_touch_db(lib):
    book_id = _add(lib, "推荐某书")
    with pytest.raises(ValueError, match="正则无效"):
        lib.regex_edit_books([book_id], "推荐(", "", target="title", rename=False)
    assert _get(lib, book_id)[0] == "推荐某书"


def test_regex_empty_title_is_skipped(lib):
    book_id = _add(lib, "推荐")
    result = lib.regex_edit_books([book_id], "推荐", "", target="title", rename=False)
    assert result["changed"] == 0
    assert result["skipped"]
    assert _get(lib, book_id)[0] == "推荐"


def test_regex_replacement_groups_work(lib):
    book_id = _add(lib, "推荐：某书")
    lib.regex_edit_books([book_id], r"推荐：(.+)", r"\1", target="title", rename=False)
    assert _get(lib, book_id)[0] == "某书"
