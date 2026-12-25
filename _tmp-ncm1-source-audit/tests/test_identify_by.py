"""`书名by作者` 这类命名的识别，以及「按文件名重新识别」的预览/落库。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import LocationKind  # noqa: E402
from novelcloud.core.util import sha256_file  # noqa: E402
from novelcloud.modules.identify import identify, parse_filename  # noqa: E402
from novelcloud.modules.parsers import parse_novel  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402

NOVEL = """第一章 夜航
风从舷边掠过，灯火在水面上拉出一条细线。

第二章 渡口
江面上没有一盏灯，只有水声。
"""


@pytest.fixture()
def rules(tmp_path):
    return RuleStore(tmp_path / "rules.json")


@pytest.mark.parametrize("name,title,author", [
    ("离婚协议by冷笑对刀锋.txt", "离婚协议", "冷笑对刀锋"),
    ("魅魔的庄园by蜀七（异世界日常）.txt", "魅魔的庄园", "蜀七"),
    ("你个骗子by白芥子（重生双重生古穿今校园）.txt", "你个骗子", "白芥子"),
    ("书名 by 作者.txt", "书名", "作者"),
    ("书名BY作者.txt", "书名", "作者"),
    ("书名by：作者.txt", "书名", "作者"),
    ("书名-by作者.txt", "书名", "作者"),
    ("书名【已完结】by作者.txt", "书名", "作者"),
    ("书名 - 作者.txt", "书名", "作者"),
    # by 前面那整段都是书名：带连字符、带标签的书名不能被 `-` 切成只剩前半截
    ("《星际-长兄如父养崽崽[穿书]》bySJ姣儿（强强 星际 甜文）.txt",
     "星际-长兄如父养崽崽", "SJ姣儿"),
    ("荔枝柿隐by北唐羽惜.txt", "荔枝柿隐", "北唐羽惜"),
    ("《荔枝柿隐》by北唐羽惜（宫廷侯爵 布衣生活）.txt", "荔枝柿隐", "北唐羽惜"),
])
def test_by_naming(rules, name, title, author):
    ident = parse_filename(name, rules)
    assert ident.title == title
    assert ident.author == author


def test_by_inside_english_title_is_not_separator(rules):
    """英文书名里的 by 不能被当成作者分隔。"""
    ident = parse_filename("Stand by Me - 某某.txt", rules)
    assert "Stand by Me" in ident.title.replace("  ", " ")
    assert ident.author == "某某"


@pytest.mark.parametrize("raw,clean", [
    ("荔枝柿隐by北唐羽惜", "荔枝柿隐"),
    ("《荔枝柿隐》by北唐羽惜", "荔枝柿隐"),
    ("Stand by Me", "Stand by Me"),
    # 正文头部字段后面还带一整段括号标签：by 和标签要一起剥掉
    ("《九年之痒》by大漠澜歌（现代 卑微教师受X霸总渣攻 1V1 HE）", "九年之痒"),
])
def test_meta_title_by_is_cleaned(raw, clean):
    """正文头部/EPUB 元数据里也常写「书名by作者」，清洗时要剥掉 by 那段。"""
    from novelcloud.modules.identify import _clean_title

    assert _clean_title(raw) == clean


def test_meta_title_does_not_override_good_filename(tmp_path):
    """文件名已经认出书名+作者时，正文里的 `书名：...` 不能再把整串 by 标签盖回来。"""
    name = "《九年之痒》by大漠澜歌（现代 卑微教师受X霸总渣攻 1V1 HE）.txt"
    path = tmp_path / name
    path.write_text(
        "书名：《九年之痒》by大漠澜歌（现代 卑微教师受X霸总渣攻 1V1 HE）\n"
        "作者：大漠澜歌\n\n第一章 开端\n正文。\n",
        encoding="utf-8",
    )
    parse = parse_novel(path)
    rules = RuleStore(tmp_path / "rules.json")
    ident = identify(name, parse, rules, "txt")
    assert ident.title == "九年之痒"
    assert ident.author == "大漠澜歌"
    assert ident.title_source in ("文件名", "内部元数据")


def test_filename_wins_over_wrong_txt_header(tmp_path):
    """TXT 开头误抓的章节名/广告语不能顶掉文件名；导入要和「按文件名识别」一致。"""
    name = "《蝙蝠搭档绝赞养成中》作者：易诃非人.txt"
    path = tmp_path / name
    path.write_text(
        "书名：韦恩夫妇横死街头！哥谭亿万孤儿将何去何从？\n"
        "作者：易诃非人\n\n第一章 开端\n正文。\n",
        encoding="utf-8",
    )
    parse = parse_novel(path)
    rules = RuleStore(tmp_path / "rules.json")
    ident = identify(name, parse, rules, "txt")
    assert ident.title == "蝙蝠搭档绝赞养成中"
    assert ident.title_source == "文件名"
    assert ident.author == "易诃非人"
    assert ident.author_source == "文件名"


def test_no_author_stays_empty(rules):
    ident = parse_filename("狂澜.txt", rules)
    assert ident.title == "狂澜"
    assert ident.author == ""
    assert ident.completion == "未知"


@pytest.fixture()
def ctx(tmp_path):
    cfg = Config(
        {"data_root": str(tmp_path / "data"), "min_free_gb": 0.2, "size_stable_seconds": 1,
         "confirm_before_library": False},
        path=tmp_path / "config.json",
    )
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    yield context
    context.shutdown()


def seed_wrong(ctx: AppContext, stored_title: str, original_name: str) -> str:
    """模拟老数据：书名里带着 by 没被识别开。"""
    lib_root = ctx.config.dir("library")
    folder = lib_root / stored_title
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / original_name
    path.write_text(NOVEL, encoding="utf-8")

    from novelcloud.modules.identify import parse_filename
    from novelcloud.modules.parsers import parse_novel

    parse = parse_novel(path)
    ident = parse_filename(original_name, ctx.rules)
    book_id = ctx.library.create_book(stored_title, "", "", "未知")
    content_id = ctx.library.ensure_content(book_id, "main", "", 0)
    file_id = ctx.library.add_file(content_id, parse, ident, path, path.name,
                                   original_name=original_name, is_current=True)
    sha = sha256_file(path)
    ctx.library.set_file_sha(file_id, sha, path.stat().st_size)
    ctx.library.add_location(file_id, LocationKind.LOCAL, str(path), state="pending",
                             size=path.stat().st_size, sha256=sha)
    return book_id


def test_reidentify_preview_does_not_write(ctx):
    book_id = seed_wrong(ctx, "离婚协议by冷笑对刀锋", "离婚协议by冷笑对刀锋.txt")
    row = ctx.library.reidentify(book_id)
    assert row["changed"] is True
    assert row["title_new"] == "离婚协议"
    assert row["author_new"] == "冷笑对刀锋"
    # 预览不改库
    assert ctx.library.get_book(book_id).title == "离婚协议by冷笑对刀锋"


def test_reidentify_apply_updates_book(ctx):
    book_id = seed_wrong(ctx, "魅魔的庄园by蜀七", "魅魔的庄园by蜀七（异世界日常）.txt")
    row = ctx.library.reidentify(book_id, apply=True)
    assert row["changed"] is True
    book = ctx.library.get_book(book_id)
    assert book.title == "魅魔的庄园"
    assert book.author == "蜀七"
    assert book.title_source == "文件名（重新识别）"


def test_reidentify_leaves_correct_books_alone(ctx):
    book_id = seed_wrong(ctx, "狂澜", "狂澜.txt")
    row = ctx.library.reidentify(book_id, apply=True)
    assert row["changed"] is False
    assert ctx.library.get_book(book_id).title == "狂澜"
    assert ctx.library.get_book(book_id).author == ""


def test_reidentify_skips_trashed_book(ctx):
    book_id = seed_wrong(ctx, "离婚协议by冷笑对刀锋", "离婚协议by冷笑对刀锋.txt")
    ctx.library.trash_book(book_id, ctx.safety, ctx.config.dir("library"))
    assert ctx.library.reidentify(book_id) is None


MOJI_NAME = (
    "í╢▓╢╖τí╖BY░ó┬▐╡─▓╗┐╔─▄╨╘ú¿╧╓┤·╢╝╩╨HE │¼╟ε├└╚╦╣ÑX▓í╜┐┼«═⌡╩▄ ╞╞╛╡╓╪╘▓ ╙╨┼░ "
    "╡┌╥╗╚╦│╞ ╩▄╚²╣█╙╨╩▒║≥╙╨╡π╬╩╠Γú⌐.txt"
)


def test_reidentify_fixes_moji_name_and_uses_filename_title(ctx):
    """乱码原文件名：作者能还原；书名以文件名为准（元数据只补缺，冲突不再拦人）。"""
    from novelcloud.db.models import Book
    from novelcloud.modules.mojibake import decode_mojibake

    book_id = seed_wrong(ctx, "捕风", MOJI_NAME)
    with ctx.db.session() as s:
        s.get(Book, book_id).title_source = "内部元数据"
    row = ctx.library.reidentify(book_id, apply=True)
    book = ctx.library.get_book(book_id)
    assert book.author == "阿罗的不可能性"
    with ctx.db.session() as s:
        names = [f.original_name for c in s.get(Book, book_id).contents for f in c.files]
    assert names and names[0].startswith("《捕风》")
    assert decode_mojibake(MOJI_NAME).startswith("《捕风》")
    assert row["changed"] is True

