"""百万级书库分页：只取一页、排序/筛选/搜索都在 SQL 完成。"""
from __future__ import annotations

import sys
from pathlib import Path

from novelcloud.db.session import Database
from novelcloud.db.models import Book, BookFile, FileLocation
from novelcloud.modules.library import LibraryService
from novelcloud.modules.upload import UploadService

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def make_lib(tmp_path):
    db = Database(tmp_path / "library.db")
    db.create_all()
    lib = LibraryService(db)
    # 现行「待上传」筛选复用 UploadService.pending_files() 清单，桩需挂上传服务，
    # 否则 pending 临时表为空、筛选永远 0 本。
    class _Ctx:
        pass

    ctx = _Ctx()
    ctx.db = db
    ctx.library = lib
    lib.upload = UploadService(ctx)
    return db, lib


def test_page_count_offset_and_search(tmp_path):
    db, lib = make_lib(tmp_path)
    ids = [
        lib.create_book("阿里", "甲", completion="已完结"),
        lib.create_book("白夜行", "乙", completion="未完结"),
        lib.create_book("曹操作", "丙", completion="未知"),
    ]
    total, page = lib.list_books_page(limit=2, offset=0)
    assert total == 3 and len(page) == 2
    assert page[0]["title"] == "阿里"
    total, page2 = lib.list_books_page(limit=2, offset=2)
    assert total == 3 and len(page2) == 1
    assert page2[0]["title"] == "曹操作"
    total, found = lib.list_books_page("白夜")
    assert total == 1 and found[0]["book_id"] == ids[1]
    db.close()


def test_completion_filter_and_author_sort(tmp_path):
    db, lib = make_lib(tmp_path)
    lib.create_book("阿里", "乙", completion="已完结")
    lib.create_book("白夜行", "甲", completion="未完结")
    total, rows = lib.list_books_page(filters={"completion": "已完结"})
    assert total == 1 and rows[0]["title"] == "阿里"
    total, rows = lib.list_books_page(sort_key="author")
    assert [r["author"] for r in rows] == ["甲", "乙"]
    db.close()


def test_archive_filter_and_sort(tmp_path):
    db, lib = make_lib(tmp_path)
    a = lib.create_book("阿里", "甲")
    b = lib.create_book("白夜行", "乙")
    lib.sync_archive_marks({a})
    total, rows = lib.list_books_page(filters={"archive": "已归档"}, archived_ids={a})
    assert total == 1 and rows[0]["book_id"] == a
    total, rows = lib.list_books_page(sort_key="archive", archived_ids={a})
    assert total == 2 and rows[0]["book_id"] == b
    assert lib.list_book_ids(archived_ids={a}) == [a, b]
    db.close()


def test_per_column_filters(tmp_path):
    db, lib = make_lib(tmp_path)
    a = lib.create_book("阿里", "甲", completion="已完结", update_seq=5)
    lib.create_book("白夜行", "乙", completion="未完结")
    content_id = lib.ensure_content(a)
    with db.session() as s:
        file = BookFile(
            content_id=content_id, format="epub", chars=1200,
            chapter_count=30, size=5 * 1024 * 1024, is_current=True,
        )
        s.add(file)
        s.flush()
        s.add(FileLocation(file_id=file.file_id, kind="cloud", state="verified"))
        book = s.get(Book, a)
        book.tags = '[{"g": "内容", "t": "甜文"}]'
        book.needs_archive = True

    def page(columns):
        return lib.list_books_page(filters={"columns": columns})[1]

    assert [r["title"] for r in page({"title": {"op": "contains", "value": "白"}})] == ["白夜行"]
    assert [r["title"] for r in page({"author": {"op": "equals", "value": "甲"}})] == ["阿里"]
    assert [r["title"] for r in page({"completion": {"op": "in", "values": ["已完结"]}})] == ["阿里"]
    assert [r["title"] for r in page({"seq": {"op": "range", "min": 5, "max": 5}})] == ["阿里"]
    assert [r["title"] for r in page({"format": {"op": "contains", "value": "epub"}})] == ["阿里"]
    assert [r["title"] for r in page({"chars": {"op": "range", "min": 1000}})] == ["阿里"]
    assert [r["title"] for r in page({"size": {"op": "range", "min": 4 * 1024 * 1024}})] == ["阿里"]
    assert [r["title"] for r in page({"cloud": {"op": "in", "values": ["verified"]}})] == ["阿里"]
    assert [r["title"] for r in page({"cloud": {"op": "in", "values": ["-"]}})] == ["白夜行"]
    assert [r["title"] for r in page({"tag": {"op": "contains", "value": "甜文"}})] == ["阿里"]
    assert [r["title"] for r in page({"chapters": {"op": "range", "min": 30, "max": 30}})] == ["阿里"]
    assert [r["title"] for r in page({"backup": {"op": "in", "values": ["-"]}})] == ["阿里", "白夜行"]
    assert [r["title"] for r in page({"archive": {"op": "in", "values": ["待归档"]}})] == ["阿里"]
    assert [r["title"] for r in page({"archive": {"op": "in", "values": ["未归档"]}})] == ["白夜行"]
    lib.sync_archive_marks({a})
    assert [r["title"] for r in page({"archive": {"op": "in", "values": ["已归档"]}})] == ["阿里"]
    db.close()


def test_same_title_different_authors_flagged_as_name_conflict(tmp_path):
    """同名、作者不同、字数差两倍以上 = 撞名的不同书，要标出来，别让人一键定版。"""
    db, lib = make_lib(tmp_path)
    book = lib.create_book("深渊", "", needs_confirm=True,
                           confirm_reason="版本差异待确认：两者差异不大，无法自动判断")
    content_id = lib.ensure_content(book)
    with db.session() as s:
        for name, chars, current in (("深渊.txt", 30000, True),
                                     ("深渊 - queen.txt", 500000, False),
                                     ("深渊 - 我心以见.txt", 85000, False)):
            row = BookFile(content_id=content_id, format="txt", chars=chars,
                           is_current=current, current_name=name)
            s.add(row)
            s.flush()
            s.add(FileLocation(file_id=row.file_id, kind="local", state="pending",
                               path=f"/lib/{name}"))
    group = next(r for r in lib.version_pending_books() if r["title"] == "深渊")
    assert group["name_conflict"] is True
    assert group["author_kinds"] == 2
    assert group["char_ratio"] >= 2

    from novelcloud.modules.library import name_conflict_of

    # 同一个人的不同写法不算撞名：未甜海/未甜海s、阿里里呀/阿里里呀~补番
    for pair in (("未甜海", "未甜海s"), ("阿里里呀", "阿里里呀~补番"),
                 ("黑马王子", "黑马王子-桑落落")):
        rows = [{"file_author": pair[0], "chars": 100}, {"file_author": pair[1], "chars": 60}]
        assert name_conflict_of(rows)[2] is False, pair
    # 字数差不够两倍时也不硬判
    rows = [{"file_author": "匿名咸鱼", "chars": 100}, {"file_author": "无暇666", "chars": 80}]
    assert name_conflict_of(rows)[2] is False
    db.close()


def test_cloud_pending_filter_matches_display(tmp_path):
    """「待上传」筛选要和列表里的标签一致：当前版没传上云就是待上传。

    老实现把筛选写成「每本书跑一遍 EXISTS」，SQLite 会把 file_locations 放在外层，
    三万本书直接卡死；而且云端位置从来不写 pending，筛选永远 0 本。
    """
    db, lib = make_lib(tmp_path)
    a = lib.create_book("阿里", "甲")
    b = lib.create_book("白夜行", "乙")
    with db.session() as s:
        fa = BookFile(content_id=lib.ensure_content(a), format="txt", is_current=True)
        fb = BookFile(content_id=lib.ensure_content(b), format="txt", is_current=True)
        s.add_all([fa, fb])
        s.flush()
        fa.current_name = "阿里 - 甲.txt"
        fb.current_name = "白夜行 - 乙.txt"
        s.add_all([
            FileLocation(file_id=fa.file_id, kind="local", state="pending",
                         path="/lib/阿里 - 甲.txt"),
            FileLocation(file_id=fb.file_id, kind="local", state="pending",
                         path="/lib/白夜行 - 乙.txt"),
            FileLocation(file_id=fb.file_id, kind="cloud", state="verified",
                         path="/cloud/白夜行 - 乙.txt"),
        ])

    total, rows = lib.list_books_page(
        filters={"columns": {"cloud": {"op": "in", "values": ["pending"]}}}
    )
    assert [r["title"] for r in rows] == ["阿里"]
    assert rows[0]["cloud"] == "pending"
    total, all_rows = lib.list_books_page()
    assert {r["title"]: r["cloud"] for r in all_rows} == {
        "阿里": "pending", "白夜行": "verified",
    }
    # 筛选和列显示用的是同一批书
    assert set(lib.list_book_ids(filters={"columns": {"cloud": {"op": "in", "values": ["pending"]}}})) == {a}
    db.close()


def test_created_at_date_range_filter(tmp_path):
    """导入时间按日期范围筛选：当天含全天，上限排他到次日 00:00:00。"""
    from datetime import datetime

    db, lib = make_lib(tmp_path)
    a = lib.create_book("十一日", "甲")
    b = lib.create_book("十二日", "乙")
    c = lib.create_book("十三日", "丙")
    with db.session() as s:
        for bid, day in ((a, 11), (b, 12), (c, 13)):
            book = s.get(Book, bid)
            book.created_at = datetime(2026, 12, day, 17, 40, 28)

    def page(columns):
        return lib.list_books_page(filters={"columns": columns})[1]

    one_day = page({"created_at": {"op": "range", "min": "2026-12-11", "max": "2026-12-11"}})
    assert {r["title"] for r in one_day} == {"十一日"}
    span = page({"created_at": {"op": "range", "min": "2026-12-11", "max": "2026-12-12"}})
    assert {r["title"] for r in span} == {"十一日", "十二日"}
    only_low = page({"created_at": {"op": "range", "min": "2026-12-13"}})
    assert {r["title"] for r in only_low} == {"十三日"}
    db.close()

