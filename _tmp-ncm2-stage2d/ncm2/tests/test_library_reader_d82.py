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
              size=1024, original="甲.txt", source="/Library/甲.txt", created_at=None):
    s.add(BookVersionRow(
        version_id=vid, book_id=bid, source_path=source, sha256=f"sha-{vid}",
        size=size, chars=chars, chapter_count=chapters, last_chapter="",
        status=status, relation="initial", original_name=original,
        created_at=created_at or datetime.now(timezone.utc),
    ))


def _file(s, fid, bid, *, size=1024, chars=100, chapters=5, original="甲.txt",
          source="/Library/甲.txt", created_at=None):
    s.add(BookFileRow(
        file_id=fid, book_id=bid, source_path=source, sha256=f"sha-{fid}",
        size=size, original_name=original, chars=chars, chapter_count=chapters,
        created_at=created_at or datetime.now(timezone.utc),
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


# ---- D8-2 复核整改：当前版本优先口径，展示 / 筛选 / 排序一致 ----

_BASE = datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_current_value_overrides_larger_history(reader):
    """历史版本字数 / 大小 / 章节都大于当前版本时，展示与筛选都取当前版本。"""
    db, reader = reader
    with db.session() as s:
        _book(s, "b1", title="旧大于新")
        # 当前版本：小值；历史版本：大值（观测时间更早）。
        _version(s, "v-cur", "b1", status=VERSION_STATUS_CURRENT,
                 chars=120, chapters=4, size=1000, created_at=_BASE)
        _version(s, "v-hist", "b1", status="historical",
                 chars=900, chapters=20, size=9000,
                 created_at=datetime(2025, 12, 30, tzinfo=timezone.utc))

    total, rows = reader.list_page()
    assert total == 1
    row = rows[0]
    # 展示值来自当前版本，而非历史最大值。
    assert row.chars == 120
    assert row.chapters == 4
    assert row.size == 1000

    # 区间筛选按当前版本口径：历史最大值落在区间也不得命中。
    assert {r.title for r in reader.search(BookQuery(chars_min=500))} == set()
    assert {r.title for r in reader.search(BookQuery(chapters_min=10))} == set()
    assert {r.title for r in reader.search(BookQuery(size_min=5000))} == set()
    # 当前值落在区间内应当命中。
    assert {r.title for r in reader.search(BookQuery(chars_max=200))} == {"旧大于新"}
    assert {r.title for r in reader.search(BookQuery(chapters_max=5))} == {"旧大于新"}
    assert {r.title for r in reader.search(BookQuery(size_max=2000))} == {"旧大于新"}


def test_no_current_falls_back_to_latest_observed(reader):
    """无 CURRENT 版本时，回退到最新观测版本；展示 / 筛选口径一致。"""
    db, reader = reader
    with db.session() as s:
        _book(s, "b2", title="无当前版本")
        # 两版均为 historical：早观测版小值，晚观测版大值。
        _version(s, "v-old", "b2", status="historical",
                 chars=50, chapters=2, size=300, created_at=_BASE)
        _version(s, "v-new", "b2", status="historical",
                 chars=500, chapters=12, size=2000,
                 created_at=datetime(2026, 1, 2, tzinfo=timezone.utc))

    total, rows = reader.list_page()
    assert total == 1
    row = rows[0]
    assert row.chars == 500
    assert row.chapters == 12
    assert row.size == 2000

    # 筛选按回退后的最新观测版本取值。
    assert {r.title for r in reader.search(BookQuery(chars_min=400))} == {"无当前版本"}
    assert {r.title for r in reader.search(BookQuery(chapters_min=10))} == {"无当前版本"}
    assert {r.title for r in reader.search(BookQuery(size_min=1000))} == {"无当前版本"}
    assert {r.title for r in reader.search(BookQuery(chars_max=100))} == set()


def test_no_current_fallback_sort_consistent(reader):
    """无 CURRENT 版本时，回退最新观测版本的排序与展示 / 筛选口径一致。"""
    db, reader = reader
    with db.session() as s:
        _book(s, "b2", title="晚观测值大")
        _version(s, "v-old", "b2", status="historical",
                 chars=50, chapters=2, size=300, created_at=_BASE)
        _version(s, "v-new", "b2", status="historical",
                 chars=500, chapters=12, size=2000,
                 created_at=datetime(2026, 1, 2, tzinfo=timezone.utc))

        _book(s, "b3", title="晚观测值小")
        _version(s, "v-x", "b3", status="historical",
                 chars=120, chapters=4, size=600, created_at=_BASE)

    desc = [r.title for r in reader.search(BookQuery(sort_key="chars", sort_desc=True))]
    assert desc == ["晚观测值大", "晚观测值小"]
    # 回退值落在筛选区间，排序结果同口径。
    rows = reader.search(BookQuery(chars_min=400, sort_key="chars", sort_desc=True))
    assert [r.title for r in rows] == ["晚观测值大"]


def test_sort_uses_current_value_not_history_max(reader):
    """字符数 / 大小 / 条目数排序按列表实际展示值（当前版本），而非历史最大值。"""
    db, reader = reader
    with db.session() as s:
        # a: 当前值最小，但历史版本值很大；b: 当前值最大；c: 当前值居中。
        _book(s, "ba", title="甲")
        _version(s, "a-cur", "ba", status=VERSION_STATUS_CURRENT,
                 chars=100, chapters=2, size=800, created_at=_BASE)
        _version(s, "a-hist", "ba", status="historical",
                 chars=999, chapters=30, size=9000,
                 created_at=datetime(2025, 12, 29, tzinfo=timezone.utc))

        _book(s, "bb", title="乙")
        _version(s, "b-cur", "bb", status=VERSION_STATUS_CURRENT,
                 chars=300, chapters=8, size=1600, created_at=_BASE)

        _book(s, "bc", title="丙")
        _version(s, "c-cur", "bc", status=VERSION_STATUS_CURRENT,
                 chars=200, chapters=5, size=1200, created_at=_BASE)

    desc = [r.title for r in reader.search(BookQuery(sort_key="chars", sort_desc=True))]
    assert desc == ["乙", "丙", "甲"]
    asc = [r.title for r in reader.search(BookQuery(sort_key="chars"))]
    assert asc == ["甲", "丙", "乙"]

    size_desc = [r.title for r in reader.search(BookQuery(sort_key="size", sort_desc=True))]
    assert size_desc == ["乙", "丙", "甲"]
    chapters_desc = [r.title for r in reader.search(BookQuery(sort_key="chapters", sort_desc=True))]
    assert chapters_desc == ["乙", "丙", "甲"]

    size_asc = [r.title for r in reader.search(BookQuery(sort_key="size"))]
    assert size_asc == ["甲", "丙", "乙"]
    chapters_asc = [r.title for r in reader.search(BookQuery(sort_key="chapters"))]
    assert chapters_asc == ["甲", "丙", "乙"]


def test_pagination_order_by_current_value_is_stable(reader):
    """按当前版本值排序跨分页时，两页顺序衔接稳定、无重复无遗漏。"""
    db, reader = reader
    with db.session() as s:
        for i in range(25):
            _book(s, f"bp{i}", title=f"书{i:02d}")
            _version(s, f"vp{i}", f"bp{i}", status=VERSION_STATUS_CURRENT,
                      chars=1000 - i, created_at=_BASE)

    first = reader.list_page(BookQuery(sort_key="chars", sort_desc=True, limit=20, offset=0))[1]
    second = reader.list_page(BookQuery(sort_key="chars", sort_desc=True, limit=20, offset=20))[1]
    chars_first = [r.chars for r in first]
    chars_second = [r.chars for r in second]
    assert len(first) == 20 and len(second) == 5
    assert chars_first == sorted(chars_first, reverse=True)
    assert chars_second == sorted(chars_second, reverse=True)
    assert max(chars_second) <= min(chars_first)
    titles = [r.title for r in first + second]
    assert len(titles) == 25 and len(set(titles)) == 25


# ---- D8-2 R1 最终复核：回退选择顺序确定化（SQL 与 Python 同一规则）----


def test_file_fallback_picks_latest_file_record(reader):
    """无版本记录、多条文件留痕：展示 / 区间筛选 / 排序同取 created_at 较新那条。"""
    db, reader = reader
    with db.session() as s:
        _book(s, "b1", title="多文件")
        _file(s, "f-old", "b1", chars=50, chapters=2, size=300,
              source="/Library/旧版.txt", created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        _file(s, "f-new", "b1", chars=500, chapters=12, size=2000,
              source="/Library/新版.txt", created_at=datetime(2026, 1, 3, tzinfo=timezone.utc))
        _book(s, "b2", title="单文件")
        _file(s, "f2", "b2", chars=120, chapters=4, size=600,
              source="/Library/单.txt", created_at=datetime(2026, 1, 2, tzinfo=timezone.utc))

    rows = reader.list_page()[1]
    by = {r.title: r for r in rows}
    assert by["多文件"].chars == 500
    assert by["多文件"].chapters == 12
    assert by["多文件"].size == 2000

    assert {r.title for r in reader.search(BookQuery(chars_min=400))} == {"多文件"}
    assert {r.title for r in reader.search(BookQuery(chars_max=100))} == set()
    assert {r.title for r in reader.search(BookQuery(size_min=1000))} == {"多文件"}

    desc = [r.title for r in reader.search(BookQuery(sort_key="chars", sort_desc=True))]
    assert desc == ["多文件", "单文件"]

    again = reader.list_page()[1]
    assert {r.title: (r.chars, r.chapters, r.size) for r in again} == {
        r.title: (r.chars, r.chapters, r.size) for r in rows
    }


def test_multiple_current_versions_pick_latest(reader):
    """多条 CURRENT 异常数据：展示 / 筛选 / 排序选中 created_at 较新那条。"""
    db, reader = reader
    with db.session() as s:
        _book(s, "b1", title="多当前")
        _version(s, "v-old", "b1", status=VERSION_STATUS_CURRENT,
                 chars=60, chapters=3, size=400,
                 created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        _version(s, "v-new", "b1", status=VERSION_STATUS_CURRENT,
                 chars=600, chapters=15, size=2200,
                 created_at=datetime(2026, 1, 3, tzinfo=timezone.utc))
        _book(s, "b2", title="单当前")
        _version(s, "v2", "b2", status=VERSION_STATUS_CURRENT,
                 chars=150, chapters=5, size=700,
                 created_at=datetime(2026, 1, 2, tzinfo=timezone.utc))

    rows = reader.list_page()[1]
    by = {r.title: r for r in rows}
    assert by["多当前"].chars == 600
    assert by["多当前"].chapters == 15
    assert by["多当前"].size == 2200

    assert {r.title for r in reader.search(BookQuery(chars_min=500))} == {"多当前"}
    assert {r.title for r in reader.search(BookQuery(chars_max=100))} == set()

    desc = [r.title for r in reader.search(BookQuery(sort_key="chars", sort_desc=True))]
    assert desc == ["多当前", "单当前"]

    again = reader.list_page()[1]
    assert {r.title: (r.chars, r.chapters, r.size) for r in again} == {
        r.title: (r.chars, r.chapters, r.size) for r in rows
    }


def test_file_fallback_tie_break_by_file_id(reader):
    """文件留痕 created_at 相同时，按 file_id 降序首条；重复查询结果一致。"""
    db, reader = reader
    same = datetime(2026, 1, 2, tzinfo=timezone.utc)
    with db.session() as s:
        _book(s, "b1", title="同刻文件")
        _file(s, "f-a", "b1", chars=200, chapters=6, size=900,
              source="/Library/甲-a.txt", created_at=same)
        _file(s, "f-b", "b1", chars=800, chapters=20, size=3000,
              source="/Library/甲-b.txt", created_at=same)

    rows = reader.list_page()[1]
    row = rows[0]
    # file_id "f-b" > "f-a"，取 f-b。
    assert row.chars == 800 and row.chapters == 20 and row.size == 3000
    again = reader.list_page()[1][0]
    assert (again.chars, again.chapters, again.size) == (row.chars, row.chapters, row.size)
