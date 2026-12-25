"""重识别时，旧书名尾部挂着的方括号标签要摘掉。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules.library import strip_merged_trailing_tag  # noqa: E402


def test_reidentify_writes_stripped_bracket_tags(tmp_path):
    from novelcloud.db.models import Book, BookContent, BookFile
    from novelcloud.db.session import Database
    from novelcloud.modules import tagging
    from novelcloud.modules.library import LibraryService
    from novelcloud.modules.rules import RuleStore

    db = Database(tmp_path / "library.db")
    db.create_all()
    lib = LibraryService(db, RuleStore(tmp_path / "rules.json"))
    with db.session() as s:
        book = Book(book_id="book_bracket_tag", title="非常态［主攻 BDSM］", author="齐暖王",
                    completion="已完结",
                    tags=tagging.as_json([{"g": "文风氛围", "t": "甜文"}]))
        content = BookContent(content_id="content_bracket_tag", book_id=book.book_id, kind="main")
        file_row = BookFile(
            file_id="file_bracket_tag", content_id=content.content_id,
            original_name="[np 更129]《非常态［主攻 BDSM］》作者：齐暖王.txt",
            current_name="非常态［主攻 BDSM］ - 齐暖王.txt",
            head_sample="",
        )
        content.files.append(file_row)
        book.contents.append(content)
        s.add(book)
        s.flush()
        book_id = book.book_id

    row = lib.reidentify(book_id, apply=True)
    assert row is not None and row["title_new"] == "非常态"
    with db.session() as s:
        book = s.get(Book, book_id)
        tags = {item["t"] for item in tagging.parse_json(book.tags)}
    assert {"主攻", "BDSM", "BL", "甜文"} <= tags


def test_tag_merged_into_filename_title_is_removed():
    assert strip_merged_trailing_tag("兽世种江山[种田]", "兽世种江山种田") == "兽世种江山"
    assert strip_merged_trailing_tag("最强星际美食[直播]", "最强星际美食直播") == "最强星际美食"


def test_clean_parsed_title_is_left_alone():
    assert strip_merged_trailing_tag("完美渣攻攻略计划(重生)", "完美渣攻攻略计划") == "完美渣攻攻略计划"


def test_real_bracket_in_title_is_not_removed():
    # 新书名和「主体+标签」对不上时不动，避免把真实书名里的括号当标签剥掉
    assert strip_merged_trailing_tag("蜜月（大房之嫁系列之三）", "蜜月") == "蜜月"
