"""版本差异逐版对比：摊平列出每版、选一版保留、其余进回收站、原因清干净后归档入库。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.modules.library import (  # noqa: E402
    AUTHOR_STATE_DIFFERENT,
    AUTHOR_STATE_SAME,
    AUTHOR_STATE_UNKNOWN,
    author_state_of,
    file_author_from_name,
)
from novelcloud.modules.reasons import categories_of  # noqa: E402

NOVEL_OLD = "第一章 起\n风从舷边掠过。\n第二章 转\n浪头压了下来。\n"
NOVEL_NEW = (
    "第一章 起\n风从舷边掠过。\n"
    "第二章 转\n浪头压了下来。\n"
    "第三章 合\n天光慢慢亮了。\n"
    "第四章 续\n船靠了岸。\n"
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


def _add_version(ctx: AppContext, book_id: str, content_id: str, sub: str, name: str,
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
    ctx.library.add_location(file_id, LocationKind.LOCAL, str(path), state="verified",
                             size=path.stat().st_size, sha256=sha)
    return file_id


def make_two_versions(ctx: AppContext, title: str, reason: str, author: str = "佚名"):
    book_id = ctx.library.create_book(title, author, "", "已完结", needs_confirm=True)
    ctx.library.flag_confirm(book_id, reason)
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    old_id = _add_version(ctx, book_id, content_id, title, f"{title}（旧）.txt", NOVEL_OLD, True)
    new_id = _add_version(ctx, book_id, content_id, title, f"{title}（新）.txt", NOVEL_NEW, False)
    return book_id, old_id, new_id


def test_version_pending_lists_every_version(ctx):
    book_id, _old_id, _new_id = make_two_versions(
        ctx, "版本对比之书", "版本差异待确认：两者差异不大，无法自动判断，建议看原文档")
    rows = ctx.library.version_pending_books()
    assert len(rows) == 1, "只有带版本差异原因的书才进对比表"
    row = rows[0]
    assert row["book_id"] == book_id
    assert len(row["files"]) == 2
    assert row["files"][0]["is_current"] is True, "当前版要排在最前面"
    for file_row in row["files"]:
        assert file_row["size"] > 0 and file_row["chars"] > 0
        assert file_row["chapter_count"] >= 1
        assert file_row["last_chapter"], "末章要有，才能看出谁更全"


def test_version_pending_can_hide_books_with_active_tasks(ctx):
    """刚点了应用、任务还在排队的书，不应该继续挤在待整理列表里。"""
    book_id, _old_id, _new_id = make_two_versions(
        ctx, "已提交待处理之书", "版本差异待确认：两者差异不大，无法自动判断")
    rows = ctx.library.version_pending_books(exclude_book_ids={book_id})
    assert all(row["book_id"] != book_id for row in rows)
    assert len(ctx.library.version_pending_books()) >= 1


def test_choose_version_trashes_other_and_clears_reason(ctx):
    book_id, old_id, new_id = make_two_versions(
        ctx, "定版之书", "版本差异待确认：新文件字数明显多于现有版本")
    result = ctx.library.apply_version_choice(
        book_id, new_id, ctx.safety, ctx.config.dir("library"),
    )
    assert result["needs_confirm"] is False, "只剩版本差异这一条时，定完版就该离开待确认"

    detail = ctx.library.book_detail(book_id)
    paths = {
        file_row["file_id"]: [loc["path"] for loc in file_row["locations"] if loc["kind"] == "local"]
        for content in detail["contents"] for file_row in content["files"]
    }
    assert paths[old_id], "旧版的位置记录不能丢"
    assert "_连载旧版" in paths[old_id][0], "舍弃的那版要挪进回收站的 _连载旧版"
    assert Path(paths[old_id][0]).exists()
    assert paths[new_id] and "_连载旧版" not in paths[new_id][0], "保留的那版要挪回书库目录"
    assert Path(paths[new_id][0]).exists()

    current = [f for c in detail["contents"] for f in c["files"] if f["is_current"]]
    assert len(current) == 1 and current[0]["file_id"] == new_id


def test_choose_version_keeps_other_reasons(ctx):
    """版本差异之外还有作者缺失时，定完版仍要留在待确认，别顺手替用户拍板。"""
    book_id, old_id, new_id = make_two_versions(
        ctx, "还有别的事之书", "作者缺失（允许留空，不猜测）；版本差异待确认：两者差异不大",
        author="")
    result = ctx.library.apply_version_choice(
        book_id, new_id, ctx.safety, ctx.config.dir("library"),
    )
    assert result["needs_confirm"] is True
    detail = ctx.library.book_detail(book_id)
    assert detail["needs_confirm"] is True
    assert "版本差异" not in (detail.get("confirm_reason") or "")
    assert "作者缺失" in (detail.get("confirm_reason") or "")


def test_confirm_author_keeps_version_reason_and_files_pending(ctx):
    """作者缺失+版本冲突：只补作者不能把书放行，版本差异还要继续处理。"""
    book_id, old_id, new_id = make_two_versions(
        ctx, "作者版本双问题", "作者缺失（允许留空，不猜测）；版本差异待确认：两者差异不大",
        author="",
    )
    ctx.confirm_book(book_id, "作者版本双问题", "补好的作者", "已完结")

    detail = ctx.library.book_detail(book_id)
    assert detail["needs_confirm"] is True, "版本冲突没处理完，不能进书库"
    assert "版本差异" in (detail.get("confirm_reason") or "")
    assert "作者缺失" not in (detail.get("confirm_reason") or "")
    # 分类是按原因拆的：作者这一类清掉后，这本还应出现在版本差异分类里。
    cats = categories_of(detail.get("confirm_reason") or "")
    assert "版本差异" in cats
    assert "作者缺失" not in cats

    paths = {
        f["file_id"]: [loc["path"] for loc in f["locations"] if loc["kind"] == "local"]
        for c in detail["contents"] for f in c["files"]
    }
    for file_id in (old_id, new_id):
        assert paths[file_id], "文件位置记录不能丢"
        assert "待确认版本" in paths[file_id][0], "还没定版，文件不能先挪进书库"

    # 用户在版本对比里选新版之后，剩余原因清空，才离开待确认。
    result = ctx.library.apply_version_choice(book_id, new_id, ctx.safety, ctx.config.dir("library"))
    assert result["needs_confirm"] is False


def test_finalize_after_choose_renames_into_library(ctx):
    book_id, _old_id, new_id = make_two_versions(
        ctx, "定版归档之书", "版本差异待确认：两者差异不大")
    ctx.library.apply_version_choice(book_id, new_id, ctx.safety, ctx.config.dir("library"))
    ctx.library.finalize_files(book_id, ctx.safety, ctx.config.dir("library"))
    detail = ctx.library.book_detail(book_id)
    local = [loc["path"] for content in detail["contents"] for file_row in content["files"]
             for loc in file_row["locations"] if loc["kind"] == "local"]
    assert local, "归档后本地记录不能丢"
    kept = [p for p in local if "_连载旧版" not in p]
    assert kept and Path(kept[0]).exists()
    assert "待确认版本" not in kept[0], "保留版要离开「待确认版本」目录"


def test_choose_version_renames_kept_file_to_clean_name(ctx):
    """保留的那版如果叫「书名 - 作者（番外）.txt」，定版要顺手改成规范名，别把旧标识带进书库。"""
    book_id = ctx.library.create_book("干净名之书", "某个作者", "", "已完结", needs_confirm=True)
    ctx.library.flag_confirm(book_id, "版本差异待确认：两者差异不大")
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    old_id = _add_version(ctx, book_id, content_id, "干净名之书",
                          "干净名之书（简短版）.txt", NOVEL_OLD, True)
    new_id = _add_version(ctx, book_id, content_id, "干净名之书",
                          "干净名之书 - 某个作者（番外）.txt", NOVEL_NEW, False)
    result = ctx.library.apply_version_choice(book_id, new_id, ctx.safety, ctx.config.dir("library"))
    assert result["kept"] == "干净名之书 - 某个作者.txt", "保留版要落成规范名，不带（番外）"
    detail = ctx.library.book_detail(book_id)
    paths = {f["file_id"]: [loc["path"] for loc in f["locations"] if loc["kind"] == "local"]
             for c in detail["contents"] for f in c["files"]}
    assert paths[new_id][0].endswith("干净名之书 - 某个作者.txt")
    assert Path(paths[new_id][0]).exists()
    assert "（番外）" not in paths[new_id][0]


def _make_duplicate_book(ctx, title, author, name, text):
    book_id = ctx.library.create_book(title, author, "", "已完结", needs_confirm=True)
    ctx.library.flag_confirm(book_id, "疑似同一本书（查重）")
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    file_id = _add_version(ctx, book_id, content_id, title, name, text, True)
    return book_id, file_id


def test_duplicate_pending_books_group_into_one_compare_row(ctx):
    old_book, old_file = _make_duplicate_book(ctx, "查重之书（旧）", "甲", "查重之书（旧）.txt", NOVEL_OLD)
    new_book, new_file = _make_duplicate_book(ctx, "查重之书", "乙", "查重之书.txt", NOVEL_NEW)

    rows = ctx.library.version_pending_books()
    assert len(rows) == 1, "同书名主体的多本独立书要聚成一组，不再显示 0 本"
    row = rows[0]
    assert row["kind"] == "duplicates"
    assert set(row["book_ids"]) == {old_book, new_book}
    assert {f["book_id"] for f in row["files"]} == {old_book, new_book}
    assert {f["book_author"] for f in row["files"]} == {"甲", "乙"}, "每行要能看到各自识别出的作者"
    assert row["files"][0]["chars"] >= row["files"][1]["chars"], "默认把最全的一本排在第一行"


def test_choose_duplicate_keeps_one_and_trashes_other(ctx):
    old_book, old_file = _make_duplicate_book(ctx, "查重定版之书（旧）", "甲", "查重定版之书（旧）.txt", NOVEL_OLD)
    new_book, new_file = _make_duplicate_book(ctx, "查重定版之书", "乙", "查重定版之书.txt", NOVEL_NEW)

    result = ctx.library.apply_duplicate_choice(
        new_book, new_file, [old_book], ctx.safety, ctx.config.dir("library"),
    )
    assert result["needs_confirm"] is False, "重复原因清干净后保留本要离开待确认"
    assert result["dropped"] == ["查重定版之书（旧）"]

    detail = ctx.library.book_detail(new_book)
    assert detail["needs_confirm"] is False
    assert "疑似同一本书" not in (detail.get("confirm_reason") or "")
    from novelcloud.db.models import Book
    with ctx.db.session() as s:
        old = s.get(Book, old_book)
        assert old.deleted_at is not None, "落选那本要整本进回收站"


def test_choose_duplicates_can_keep_more_than_one(ctx):
    """一组里有重名也有不重名：勾中的两本都留下，只把没勾的那本送回收站。"""
    from novelcloud.db.models import Book

    a_book, a_file = _make_duplicate_book(ctx, "多留之书（甲本）", "甲", "多留之书（甲本）.txt", NOVEL_OLD)
    b_book, b_file = _make_duplicate_book(ctx, "多留之书", "乙", "多留之书.txt", NOVEL_OLD)
    c_book, c_file = _make_duplicate_book(ctx, "多留之书（丙本）", "丙", "多留之书（丙本）.txt", NOVEL_NEW)

    keeps = [{"book_id": a_book, "file_id": a_file}, {"book_id": b_book, "file_id": b_file}]
    result = ctx.library.apply_duplicate_choices(
        keeps, [c_book], ctx.safety, ctx.config.dir("library"),
    )
    assert set(result["kept_book_ids"]) == {a_book, b_book}
    assert result["dropped"] == ["多留之书（丙本）"]
    for book_id in (a_book, b_book):
        detail = ctx.library.book_detail(book_id)
        assert detail["needs_confirm"] is False
        assert "疑似同一本书" not in (detail.get("confirm_reason") or "")
        assert result["needs_confirm"][book_id] is False
    with ctx.db.session() as s:
        assert s.get(Book, c_book).deleted_at is not None, "没勾的那本才进回收站"
        assert s.get(Book, a_book).deleted_at is None
        assert s.get(Book, b_book).deleted_at is None


def test_file_author_comes_from_each_file_not_book_author():
    assert file_author_from_name(
        "豢养 - 粉色蒸馏水.txt",
        "[更113]《（cod乙女）豢养（nph）》作者：粉色蒸馏水.txt",
        "豢养",
    ) == "粉色蒸馏水"
    assert file_author_from_name(
        "变态.txt",
        "[完结25]变态（bdsm日常系） 作家：怀倦几夏.txt",
        "变态",
    ) == "怀倦几夏", "作者/作家/著者这几种写法都要认"
    assert file_author_from_name(
        "裙下之臣.txt",
        "[综武侠女攻]裙下之臣  完结.txt",
        "裙下之臣",
    ) == "", "认不出来要留空，不能拿整本作者冒充"


def test_file_author_ignores_trailing_tags():
    assert file_author_from_name("共枕欢 - 八级大狂风（1v2 ntr）.txt", "", "共枕欢") == "八级大狂风"
    assert file_author_from_name("刻舟求剑 - 木子（完结+番外全）.txt", "", "刻舟求剑") == "木子"


def test_author_state_groups_same_different_unknown():
    assert author_state_of([{"file_author": "甲"}, {"file_author": "甲"}]) == AUTHOR_STATE_SAME
    assert author_state_of([{"file_author": "甲"}, {"file_author": "乙"}]) == AUTHOR_STATE_DIFFERENT
    assert author_state_of([{"file_author": "甲"}, {"file_author": ""}]) == AUTHOR_STATE_DIFFERENT, \
        "有作者但有的版本缺失，也算不齐，要单拎出来核对"
    assert author_state_of([{"file_author": ""}, {"file_author": ""}]) == AUTHOR_STATE_UNKNOWN


def test_version_pending_books_carry_author_state_and_file_author(ctx):
    same_book = ctx.library.create_book("作者一致分组", "甲", "", "已完结", needs_confirm=True)
    ctx.library.flag_confirm(same_book, "版本差异待确认：两者差异不大")
    same_content = ctx.library.ensure_content(same_book, "main", "", 0)
    _add_version(ctx, same_book, same_content, "作者一致分组",
                 "作者一致分组 - 甲（旧）.txt", NOVEL_OLD, True)
    _add_version(ctx, same_book, same_content, "作者一致分组",
                 "作者一致分组 - 甲（新）.txt", NOVEL_NEW, False)

    diff_book = ctx.library.create_book("作者不同分组", "甲", "", "已完结", needs_confirm=True)
    ctx.library.flag_confirm(diff_book, "版本差异待确认：两者差异不大")
    diff_content = ctx.library.ensure_content(diff_book, "main", "", 0)
    _add_version(ctx, diff_book, diff_content, "作者不同分组",
                 "作者不同分组 - 甲.txt", NOVEL_OLD, True)
    _add_version(ctx, diff_book, diff_content, "作者不同分组",
                 "作者不同分组 - 乙.txt", NOVEL_NEW, False)

    unknown_book = ctx.library.create_book("作者未知分组", "", "", "已完结", needs_confirm=True)
    ctx.library.flag_confirm(unknown_book, "版本差异待确认：两者差异不大")
    unknown_content = ctx.library.ensure_content(unknown_book, "main", "", 0)
    _add_version(ctx, unknown_book, unknown_content, "作者未知分组", "作者未知分组.txt", NOVEL_OLD, True)
    _add_version(ctx, unknown_book, unknown_content, "作者未知分组", "作者未知分组（另一版）.txt", NOVEL_NEW, False)

    rows = {row["book_id"]: row for row in ctx.library.version_pending_books()}
    assert rows[same_book]["author_state"] == AUTHOR_STATE_SAME
    assert rows[diff_book]["author_state"] == AUTHOR_STATE_DIFFERENT
    assert rows[unknown_book]["author_state"] == AUTHOR_STATE_UNKNOWN
    assert {f["file_author"] for f in rows[diff_book]["files"]} == {"甲", "乙"}
    assert all(f["file_author"] == "甲" for f in rows[same_book]["files"])

