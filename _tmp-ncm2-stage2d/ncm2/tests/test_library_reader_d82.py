"""D8-2 资料管理只读层隔离测试：13 字段读取、筛选、排序、分页、组合与空值兜底。

全部使用隔离 SQLite、临时目录与虚构数据；不读取正文内容，不连接正式库 / 云盘。
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.library.models import LIBRARY_COLUMNS
from ncm2.library.orm import (
    BookFileRow,
    BookRow,
    BookVersionRow,
    RemoteIdentityLinkRow,
)
from ncm2.library.reader import BookQuery, LibraryReader, VERSION_STATUS_CURRENT


def _book(s, bid, *, title, author="作者", completion="未完结", rating=1,
          platform="长佩", tags="[]", cleaned=False, confirmed=False):
    now = datetime.now(timezone.utc)
    row = BookRow(
        book_id=bid, title=title, author=author, sort_title=title, sort_author=author,
        summary="", tags=tags, completion=completion, rating=rating,
        source_platform=platform, body_cleaned=cleaned, confirmed=confirmed,
        needs_confirm=False, title_flagged=False, author_pending=False,
        created_at=now, updated_at=now,
    )
    s.add(row)
    return row


def _version(s, vid, bid, *, status=VERSION_STATUS_CURRENT, chars=100, chapters=5,
              size=1024, original="甲.txt", source="/Library/甲.txt"):
    s.add(BookVersionRow(
        version_id=vid, book_id=bid, source_path=source, sha256=f"sha-{vid}",
        size=size, chars=chars, chapter_count=chapters, last_chapter="",
        status=status, relation="initial", original_name=original,
    ))


def _file(s, fid, bid, *, size=1024, chars=100, chapters=5, original="甲.txt",
          source="/Library/甲.txt"):
    s.add(BookFileRow(
        file_id=fid, book_id=bid, source_path=source, sha256=f"sha-{fid}",
        size=size, original_name=original, chars=chars, chapter_count=chapters,
    ))


def _link(s, lid, bid, link_state="matched"):
    s.add(RemoteIdentityLinkRow(
        link_id=lid, book_id=bid, backend="lansod", object_key=bid,
        fingerprint="", fingerprint_algorithm="sha256", link_state=link_state,
    ))


@pytest.fixture()
def reader(tmp_path: Path):
    db = Database(tmp_path / "d82.db")
    db.create_all()
    yield db, LibraryReader(db)
    db.close()


def test_column_schema_has_thirteen_fields():
    # 任务书固定 13 个字段，顺序不可随意调换。
    assert len(LIBRARY_COLUMNS) == 13
    assert [c["key"] for c in LIBRARY_COLUMNS] == [
        "title", "author", "completion", "tag", "chars", "size", "seq",
        "chapters", "sync_status", "created_at", "file_format", "rating",
        "body_cleaned",
    ]


def test_fields_populated_from_version_aggregates(reader):
    db, reader = reader
    with db.session() as s:
        _book(s, "b1", title="河上月色", author="林晚照", completion="已完结",
              rating=3, tags='[{"g":"题材","t":"日常"}]', cleaned=True, confirmed=True)
        _version(s, "v1", "b1", status=VERSION_STATUS_CURRENT, chars=320, chapters=12,
                 size=2048, original="月色.txt")
        _version(s, "v2", "b1", status="historical", chars=200, chapters=10,
                 size=1800, original="月色旧版.txt")
        _file(s, "f1", "b1", size=2048, chars=320, chapters=12)
        _link(s, "l1", "b1", "matched")

    total, rows = reader.list_page()
    assert total == 1
    row = rows[0]
    assert row.title == "河上月色"
    assert row.author == "林晚照"
    assert row.completion == "已完结"
    assert "日常" in row.tag_text
    assert row.chars == 320          # 取当前版本，而非历史版本
    assert row.chapters == 12
    assert row.size == 2048
    assert row.seq == 2              # 版本条目数（版本留痕）
    assert row.file_format == "txt"
    assert row.sync_status == "已关联"
    assert row.rating == 3
    assert row.body_cleaned is True
    assert row.created_at is not None


def test_missing_aggregates_render_unknown_not_fabricated(reader):
    db, reader = reader
    with db.session() as s:
        _book(s, "b-empty", title="孤本", author="", tags="[]")
    total, rows = reader.list_page()
    assert total == 1
    row = rows[0]
    assert row.chars == 0 and row.size == 0 and row.seq == 0 and row.chapters == 0
    assert row.file_format == ""
    assert row.sync_status == "未知"
    assert row.tag_text == ""


def test_filters_by_choice_and_text(reader):
    db, reader = reader
    with db.session() as s:
        _book(s, "b1", title="甲", completion="已完结", rating=3, platform="长佩",
              tags='[{"g":"题材","t":"日常"}]', cleaned=True)
        _book(s, "b2", title="乙", completion="未完结", rating=2, platform="废文",
              tags='[{"g":"题材","t":"残篇"}]', cleaned=False)
        _version(s, "v1", "b1", original="甲.txt")
        _version(s, "v2", "b2", original="乙.epub")
        _link(s, "l1", "b1", "matched")

    assert {r.title for r in reader.search(BookQuery(completion="已完结"))} == {"甲"}
    assert {r.title for r in reader.search(BookQuery(rating=2))} == {"乙"}
    assert {r.title for r in reader.search(BookQuery(source_platform="废文"))} == {"乙"}
    assert {r.title for r in reader.search(BookQuery(tag="残篇"))} == {"乙"}
    assert {r.title for r in reader.search(BookQuery(file_format="epub"))} == {"乙"}
    assert {r.title for r in reader.search(BookQuery(sync_status="已关联"))} == {"甲"}
    assert {r.title for r in reader.search(BookQuery(sync_status="未知"))} == {"乙"}
    assert {r.title for r in reader.search(BookQuery(body_cleaned=True))} == {"甲"}


def test_range_filters_on_aggregates(reader):
    db, reader = reader
    with db.session() as s:
        _book(s, "b1", title="大")
        _version(s, "v1", "b1", chars=800, chapters=30, size=4096)
        _book(s, "b2", title="小")
        _version(s, "v2", "b2", chars=120, chapters=3, size=256)

    assert {r.title for r in reader.search(BookQuery(chars_min=300))} == {"大"}
    assert {r.title for r in reader.search(BookQuery(chars_max=300))} == {"小"}
    assert {r.title for r in reader.search(BookQuery(chapters_min=10))} == {"大"}
    assert {r.title for r in reader.search(BookQuery(size_min=1000))} == {"大"}
    assert {r.title for r in reader.search(BookQuery(seq_min=1))} == {"大", "小"}


def test_combination_filter(reader):
    db, reader = reader
    with db.session() as s:
        _book(s, "b1", title="甲", completion="已完结", rating=3,
              tags='[{"g":"题材","t":"日常"}]')
        _book(s, "b2", title="乙", completion="已完结", rating=2,
              tags='[{"g":"题材","t":"日常"}]')
        _book(s, "b3", title="丙", completion="未完结", rating=3,
              tags='[{"g":"题材","t":"残篇"}]')

    rows = reader.search(BookQuery(completion="已完结", rating=3, tag="日常"))
    assert [r.title for r in rows] == ["甲"]
    # 清除全部条件后恢复完整列表。
    assert reader.count(BookQuery()) == 3


def test_sort_asc_desc(reader):
    db, reader = reader
    with db.session() as s:
        for i, title in enumerate(("甲", "乙", "丙")):
            _book(s, f"b{i}", title=title, rating=i)
            _version(s, f"v{i}", f"b{i}", chars=100 * (i + 1))

    asc = [r.title for r in reader.search(BookQuery(sort_key="title"))]
    desc = [r.title for r in reader.search(BookQuery(sort_key="title", sort_desc=True))]
    assert asc == list(reversed(desc))

    chars_desc = [r.title for r in reader.search(BookQuery(sort_key="chars", sort_desc=True))]
    assert chars_desc == ["丙", "乙", "甲"]
    rating_asc = [r.title for r in reader.search(BookQuery(sort_key="rating"))]
    assert [r.rating for r in reader.search(BookQuery(sort_key="rating"))] == [0, 1, 2]


def test_pagination_spans_pages_and_count(reader):
    db, reader = reader
    with db.session() as s:
        for i in range(25):
            _book(s, f"b{i}", title=f"书{i:02d}", completion="已完结" if i < 5 else "未完结")

    total, first = reader.list_page(BookQuery(limit=20, offset=0))
    assert total == 25
    assert len(first) == 20
    total, second = reader.list_page(BookQuery(limit=20, offset=20))
    assert total == 25
    assert len(second) == 5
    # 越界 offset 返回空。
    total, past = reader.list_page(BookQuery(limit=20, offset=40))
    assert total == 25 and past == []

    # 跨分页筛选：5 本已完结单独成页。
    total, rows = reader.list_page(BookQuery(completion="已完结", limit=20, offset=0))
    assert total == 5 and len(rows) == 5


def test_empty_keyword_and_unknown_metadata(reader):
    db, reader = reader
    with db.session() as s:
        _book(s, "b1", title="存在", author="", tags="[]", completion="未知")

    total, rows = reader.list_page(BookQuery(keyword="不存在的词"))
    assert total == 0 and rows == []
    # 空作者 / 空标签不崩，未知完成态落兜底。
    total, rows = reader.list_page()
    assert rows[0].author == ""
    assert rows[0].completion == "未知"
    assert rows[0].tag_text == ""
