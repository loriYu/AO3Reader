"""同名不同书：书名一样时必须用不同作者区分，拆成独立书；同名同作者按版本处理。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402

NOVEL_OLD = "第一章 起\n风从舷边掠过。\n"
NOVEL_NEW = (
    "第一章 起\n风从舷边掠过。\n"
    "第二章 转\n浪头压了下来。\n"
    "第三章 合\n天光慢慢亮了。\n"
)


@pytest.fixture()
def ctx(tmp_path):
    cfg = Config(
        {"data_root": str(tmp_path / "data"), "min_free_gb": 0.2,
         "size_stable_seconds": 1, "confirm_before_library": False},
        path=tmp_path / "config.json",
    )
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    yield context
    context.shutdown()


def _add_version(ctx: AppContext, content_id: str, sub: str, name: str,
                 text: str, is_current: bool) -> str:
    from novelcloud.constants import LocationKind
    from novelcloud.core.util import sha256_file
    from novelcloud.modules.identify import parse_filename
    from novelcloud.modules.parsers import parse_novel

    root = Path(ctx.config.dir("library")) / sub / "待确认版本"
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    path.write_text(text, encoding="utf-8")
    parse = parse_novel(path)
    ident = parse_filename(path.name, ctx.rules)
    file_id = ctx.library.add_file(content_id, parse, ident, path, path.name,
                                   original_name=path.name, is_current=is_current)
    sha = sha256_file(path)
    ctx.library.set_file_sha(file_id, sha, path.stat().st_size)
    ctx.library.add_location(file_id, LocationKind.LOCAL, str(path), state="pending",
                             size=path.stat().st_size, sha256=sha)
    return file_id


def make_two_versions(ctx: AppContext, title: str, author: str = "佚名"):
    book_id = ctx.library.create_book(title, author, "", "已完结", needs_confirm=True)
    ctx.library.flag_confirm(book_id, "版本差异待确认：新文件更完整（章节或字数更多）")
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    old_id = _add_version(ctx, content_id, title, f"{title}（旧）.txt", NOVEL_OLD, True)
    new_id = _add_version(ctx, content_id, title, f"{title}（新）.txt", NOVEL_NEW, False)
    return book_id, content_id, old_id, new_id


def test_split_makes_second_independent_book(ctx):
    book_id, _content_id, old_id, new_id = make_two_versions(ctx, "撞名之书")
    result = ctx.library.split_version_into_book(
        book_id, new_id, "撞名之书别本", "佚名", "已完结",
        safety=ctx.safety, library_root=ctx.config.dir("library"),
    )
    assert result["title"] == "撞名之书别本"
    assert Path(result["path"]).exists()
    assert "撞名之书别本" in result["path"]

    old = ctx.library.book_detail(book_id)
    assert old["needs_confirm"] is False, "原书只剩当前版，版本差异原因应清掉"
    old_files = [f for c in old["contents"] for f in c["files"]]
    assert [f["file_id"] for f in old_files] == [old_id]
    assert old_files[0]["is_current"] is True

    new = ctx.library.book_detail(result["book_id"])
    assert new["title"] == "撞名之书别本"
    assert new["needs_confirm"] is False
    new_files = [f for c in new["contents"] for f in c["files"]]
    assert [f["file_id"] for f in new_files] == [new_id]
    assert new_files[0]["is_current"] is True
    assert any(loc["kind"] == "local" and Path(loc["path"]).exists()
               for loc in new_files[0]["locations"])

    with ctx.db.session() as s:
        from novelcloud.db.models import Book
        books = s.query(Book).filter(Book.title.in_(["撞名之书", "撞名之书别本"]),
                                     Book.deleted_at.is_(None)).all()
        assert {b.title for b in books} == {"撞名之书", "撞名之书别本"}


def test_split_current_with_authorless_retained_needs_marker(ctx):
    """留下来的那版没作者时，原书作者不变，拆出的书作者相同就会撞路径 → 必须填区分标记。"""
    book_id = ctx.library.create_book("搁浅", "酥皮泡芙", "", "已完结", needs_confirm=True)
    ctx.library.flag_confirm(book_id, "版本差异待确认：新文件更完整（章节或字数更多）")
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    current_id = _add_version(ctx, content_id, "搁浅", "搁浅.txt", NOVEL_NEW, True)
    _add_version(ctx, content_id, "搁浅", "搁浅（2）.txt", NOVEL_OLD, False)

    with pytest.raises(ValueError) as err:
        ctx.library.split_version_into_book(
            book_id, current_id, "搁浅", "酥皮泡芙", "已完结",
            safety=ctx.safety, library_root=Path(ctx.config.dir("library")),
        )
    assert "区分标记" in str(err.value)

    result = ctx.library.split_version_into_book(
        book_id, current_id, "搁浅", "酥皮泡芙", "已完结",
        safety=ctx.safety, library_root=Path(ctx.config.dir("library")),
        confirm_two_books=True, distinguish_tag="未署名",
    )
    assert "未署名" in result["file_name"]


def test_same_title_requires_different_author(ctx):
    """同名不同作者：按作者区分，不再加「另本」。"""
    book_id, _content_id, _old_id, new_id = make_two_versions(ctx, "完全撞名")
    result = ctx.library.split_version_into_book(
        book_id, new_id, "完全撞名", "另一作者", "已完结",
        safety=ctx.safety, library_root=ctx.config.dir("library"),
    )
    assert result["title"] == "完全撞名"
    assert result["file_name"] == "完全撞名 - 另一作者.txt"
    assert "另本" not in result["file_name"]
    assert Path(result["path"]).exists()

    new = ctx.library.book_detail(result["book_id"])
    assert new["title"] == "完全撞名"
    new_files = [f for c in new["contents"] for f in c["files"]]
    assert new_files[0]["current_name"] == result["file_name"]
    with ctx.db.session() as s:
        from novelcloud.db.models import BookFile
        row = s.get(BookFile, new_id)
        assert "另本" not in (row.version_tag or "")


def test_same_title_empty_authors_require_user_confirmation(ctx):
    """书名一样、作者都为空：可能是两本，必须用户确认并给区分标记。"""
    book_id, _content_id, _old_id, new_id = make_two_versions(ctx, "无作者", author="")
    with pytest.raises(ValueError, match="系统无法自动判断"):
        ctx.library.split_version_into_book(
            book_id, new_id, "无作者", "", "已完结",
            safety=ctx.safety, library_root=ctx.config.dir("library"),
        )
    with pytest.raises(ValueError, match="区分标记"):
        ctx.library.split_version_into_book(
            book_id, new_id, "无作者", "", "已完结", confirm_two_books=True,
            safety=ctx.safety, library_root=ctx.config.dir("library"),
        )

    result = ctx.library.split_version_into_book(
        book_id, new_id, "无作者", "", "已完结", confirm_two_books=True,
        distinguish_tag="乙",
        safety=ctx.safety, library_root=ctx.config.dir("library"),
    )
    assert result["file_name"] == "无作者（乙）.txt"
    assert "另本" not in result["file_name"]
    assert Path(result["path"]).exists()


def test_split_current_promotes_remaining_and_adopts_its_author(ctx):
    """拆当前版（作者未知）时，原书改留另一版，并用另一版作者继续区分。"""
    book_id, _content_id, old_id, new_id = make_two_versions(
        ctx, "反向拆分", author="",
    )
    result = ctx.library.split_version_into_book(
        book_id, old_id, "反向拆分", "", "已完结",
        retained_file_id=new_id, retained_author="罐装酱油",
        safety=ctx.safety, library_root=ctx.config.dir("library"),
    )
    assert Path(result["path"]).exists()

    old = ctx.library.book_detail(book_id)
    assert old["author"] == "罐装酱油"
    old_files = [f for c in old["contents"] for f in c["files"]]
    assert [f["file_id"] for f in old_files] == [new_id]
    assert old_files[0]["is_current"] is True, "原书必须还有当前版"

    new = ctx.library.book_detail(result["book_id"])
    assert new["author"] == ""
    new_files = [f for c in new["contents"] for f in c["files"]]
    assert [f["file_id"] for f in new_files] == [old_id]
    assert new_files[0]["is_current"] is True


def test_split_archived_current_moves_remote_copies_to_new_book(ctx):
    """当前版只剩云端/ZIP 时也能拆：远端位置随文件转给新书，原书改用另一版。"""
    from novelcloud.constants import LocationKind
    from novelcloud.db.models import BookFile, FileLocation

    book_id, _content_id, old_id, new_id = make_two_versions(
        ctx, "归档拆分", author="",
    )
    with ctx.db.session() as s:
        row = s.get(BookFile, old_id)
        row.current_name = "归档拆分.txt"
        local = next(l for l in row.locations if l.kind == LocationKind.LOCAL)
        Path(local.path).unlink()
        local.state = "archived_deleted"
        s.add(FileLocation(file_id=old_id, kind=LocationKind.CLOUD,
                           path="小说书库/完结未知/G/归档拆分.txt", state="verified"))
        s.add(FileLocation(file_id=old_id, kind=LocationKind.ARCHIVE,
                           path=str(ctx.config.dir("archive") / "完结未知" / "G.zip"),
                           state="verified"))
    index = ctx.archive.read_index()
    index.setdefault("books", []).append({
        "book_id": book_id, "title": "归档拆分", "author": "",
        "archive": "完结未知/G.zip",
        "files": [{"file_id": old_id, "inner_name": "归档拆分.txt"}],
    })
    ctx.archive.write_index(index)

    result = ctx.library.split_version_into_book(
        book_id, old_id, "归档拆分", "", "已完结",
        retained_file_id=new_id, retained_author="罐装酱油",
        safety=ctx.safety, library_root=ctx.config.dir("library"),
        archive_service=ctx.archive,
    )
    assert result["path"].endswith("归档拆分.txt")

    old = ctx.library.book_detail(book_id)
    assert old["author"] == "罐装酱油"
    old_files = [f for c in old["contents"] for f in c["files"]]
    assert old_files[0]["file_id"] == new_id and old_files[0]["is_current"] is True

    new = ctx.library.book_detail(result["book_id"])
    new_files = [f for c in new["contents"] for f in c["files"]]
    assert new_files[0]["file_id"] == old_id
    kinds = {loc["kind"] for loc in new_files[0]["locations"]}
    assert {"cloud", "archive"} <= kinds
    assert not any(loc["kind"] == "local" and loc["state"] == "pending"
                   for loc in new_files[0]["locations"])

    archived = [e for e in ctx.archive.read_index()["books"]
                if e.get("book_id") == result["book_id"]]
    assert archived, "归档索引应改挂到新书"
    assert not [e for e in ctx.archive.read_index()["books"] if e.get("book_id") == book_id]


def test_split_all_versions_leaves_one_book_per_version(ctx):
    """同名下混了三本不同的书：逐版拆完，每本一版，版本差异原因清掉。

    「豢养」就是这种（4 版、3 个作者）；整组拆成独立书走的就是连续调用这条路。
    """
    from novelcloud.db.models import Book

    book_id = ctx.library.create_book("豢养", "", "", "未知", needs_confirm=True)
    ctx.library.flag_confirm(book_id, "版本差异待确认：新文件更完整（章节或字数更多）")
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    _add_version(ctx, content_id, "豢养", "豢养.txt", NOVEL_OLD, True)
    b_id = _add_version(ctx, content_id, "豢养", "豢养 - 奶格格.txt", NOVEL_OLD, False)
    c_id = _add_version(ctx, content_id, "豢养", "豢养 - 粉色蒸馏水.txt", NOVEL_NEW, False)

    made = []
    for file_id, author in ((b_id, "奶格格"), (c_id, "粉色蒸馏水")):
        result = ctx.library.split_version_into_book(
            book_id, file_id, "豢养", author, "未知",
            safety=ctx.safety, library_root=ctx.config.dir("library"),
        )
        made.append(result["book_id"])

    with ctx.db.session() as s:
        books = s.query(Book).filter(Book.title == "豢养", Book.deleted_at.is_(None)).all()
        assert len(books) == 3
        assert {b.author for b in books} == {"", "奶格格", "粉色蒸馏水"}
        for book in books:
            files = [f for c in book.contents for f in c.files]
            assert len(files) == 1 and files[0].is_current is True
    kept = ctx.library.book_detail(book_id)
    assert kept["needs_confirm"] is False and "版本差异" not in (kept["confirm_reason"] or "")
    assert len({Path(ctx.library.book_detail(bid)["contents"][0]["files"][0]["locations"][0]["path"])
                for bid in [book_id] + made}) == 3, "三本各占一个路径，不能撞在一起"


def test_split_keeps_old_pending_when_more_versions_remain(ctx):
    book_id, content_id, _old_id, new_id = make_two_versions(ctx, "三版之书")
    _third = _add_version(ctx, content_id, "三版之书", "三版之书（第三）.txt", NOVEL_NEW, False)
    ctx.library.split_version_into_book(
        book_id, new_id, "三版之书别本", "佚名", "已完结",
        safety=ctx.safety, library_root=ctx.config.dir("library"),
    )
    old = ctx.library.book_detail(book_id)
    assert old["needs_confirm"] is True, "原书还剩两个版本，不能把版本差异原因清掉"
    assert "版本差异" in old["confirm_reason"]


A_TEXT = "文案：A 版讲的是出海那一趟，船在夜里靠岸。\n\n第一章 起\n风从舷边掠过。\n"
B_TEXT = "文案：B 版讲的是进山那一趟，雪在午后化开。\n\n第一章 起\n风从舷边掠过。\n"


def test_split_recomputes_summary_for_both_books(ctx):
    """拆当前版：新书拿自己正文的简介，原书拿留下来的那一版的简介，两本不能一样。"""
    from novelcloud.db.models import Book
    from novelcloud.modules.tagging import summary_of

    book_id = ctx.library.create_book("同简介之书", "佚名", "", "已完结", needs_confirm=True)
    ctx.library.flag_confirm(book_id, "版本差异待确认：新文件更完整（章节或字数更多）")
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    a_id = _add_version(ctx, content_id, "同简介之书", "同简介之书（A）.txt", A_TEXT, True)
    b_id = _add_version(ctx, content_id, "同简介之书", "同简介之书（B）.txt", B_TEXT, False)
    with ctx.db.session() as s:
        s.get(Book, book_id).summary = summary_of(A_TEXT, 300)

    result = ctx.library.split_version_into_book(
        book_id, a_id, "同简介之书", "罐装酱油", "已完结",
        retained_file_id=b_id, retained_author="佚名",
        safety=ctx.safety, library_root=ctx.config.dir("library"),
    )

    kept = ctx.library.book_detail(book_id)
    split = ctx.library.book_detail(result["book_id"])
    assert "A 版" in split["summary"], "拆出去的那本要带自己正文里的简介"
    assert "B 版" in kept["summary"], "原书要按保留下来的那一版重算简介"
    assert split["summary"] != kept["summary"]


def test_split_without_current_change_keeps_other_summary(ctx):
    """拆的不是当前版时，原书当前版没变，简介不该被改掉。"""
    from novelcloud.db.models import Book

    book_id, _content_id, a_id, b_id = make_two_versions(ctx, "原书不动")
    with ctx.db.session() as s:
        s.get(Book, book_id).summary = "原书自己的简介"
    ctx.library.split_version_into_book(
        book_id, b_id, "另一本书", "罐装酱油", "已完结",
        safety=ctx.safety, library_root=ctx.config.dir("library"),
    )
    assert ctx.library.book_detail(book_id)["summary"] == "原书自己的简介"
