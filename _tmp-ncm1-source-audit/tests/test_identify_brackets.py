"""括号不闭合的文件名（实测常见）不能把书名/作者带偏。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules.identify import parse_filename  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402


@pytest.fixture()
def rules(tmp_path):
    return RuleStore(tmp_path / "rules.json")


def test_unclosed_paren_tail_is_stripped(rules):
    """《傻了吧，爷会飞！》作者：打僵尸（异能 打脸…（缺右括号）"""
    ident = parse_filename("《傻了吧，爷会飞！》作者：打僵尸（异能 打脸 无脑爽文 萌宠 变异天使受_返祖后羿攻.txt", rules)
    assert ident.title == "傻了吧，爷会飞！"
    assert ident.author == "打僵尸"


def test_closed_paren_still_works(rules):
    ident = parse_filename("《傻了吧，爷会飞！》作者：打僵尸（异能 打脸 无脑爽文 萌宠 变异天使受）_返祖后羿攻.txt", rules)
    assert ident.title == "傻了吧，爷会飞！"
    assert ident.author == "打僵尸"


def test_unclosed_bracket_keeps_status(rules):
    """【未完结 少了右括号，也别把状态词塞进作者。"""
    ident = parse_filename("《某某》作者：某人【未完结.txt", rules)
    assert ident.title == "某某"
    assert ident.author == "某人"
    assert ident.completion == "未完结"


def test_closed_bracket_status(rules):
    ident = parse_filename("《某某》作者：某人（未完结）.txt", rules)
    assert ident.title == "某某"
    assert ident.author == "某人"
    assert ident.completion == "未完结"


def test_plain_author_suffix_unchanged(rules):
    ident = parse_filename("书名（全本）作者：某人.txt", rules)
    assert ident.title == "书名"
    assert ident.author == "某人"
    assert ident.completion == "已完结"


def test_dash_style_still_works(rules):
    ident = parse_filename("普通书名 - 某作者.txt", rules)
    assert ident.title == "普通书名"
    assert ident.author == "某作者"


def test_author_never_keeps_brackets(rules):
    """作者字段无论如何都不该带括号残片。"""
    for name in (
        "《某书》作者：某人（异能 打脸.txt",
        "《某书》作者：某人【连载中.txt",
        "某书(标签 - 某作者.txt",
    ):
        ident = parse_filename(name, rules)
        assert "（" not in ident.author and "【" not in ident.author


def test_corner_bracket_recommend_prefix_is_removed(rules):
    """网盘推荐名常写成「『推』 书名」，『推』不是书名。"""
    ident = parse_filename("『推』 爱人每天都在自己虐自己 - 咸鱼卖花.txt", rules)
    assert ident.title == "爱人每天都在自己虐自己"
    assert ident.author == "咸鱼卖花"


def test_corner_bracket_tag_is_stripped_from_title(rules):
    ident = parse_filename("满城落灯辉『主师徒』 - 霜泽.txt", rules)
    assert ident.title == "满城落灯辉"
    assert ident.author == "霜泽"


def test_trailing_dashes_removed_from_author(rules):
    """作者名尾部的 -- / --- 是标签切剩的横线，不是笔名。"""
    for raw, want in (
        ("白色海岸 - 春潮带雨0309--.txt", "春潮带雨0309"),
        ("白眼神 - 九十九介介---.txt", "九十九介介"),
        ("某书 - 霜泽—–.txt", "霜泽"),
    ):
        ident = parse_filename(raw, rules)
        assert ident.author == want


def test_fullwidth_square_bracket_tag_is_stripped_from_title(rules):
    """`［主攻 BDSM］` 这类全角方括号标签不能留在书名里。"""
    ident = parse_filename("《非常态［主攻 BDSM］》作者：齐暖王.txt", rules)
    assert ident.title == "非常态"
    assert ident.author == "齐暖王"


def test_fullwidth_bracket_tag_with_serial_number(rules):
    ident = parse_filename("[np 更129]《非常态［主攻 BDSM］》作者：齐暖王.txt", rules)
    assert ident.title == "非常态"
    assert ident.author == "齐暖王"
    assert ident.update_seq == 129


def test_fullwidth_bracket_tag_after_space(rules):
    ident = parse_filename("哥哥把腿张开［骨科］.txt", rules)
    assert ident.title == "哥哥把腿张开"


def test_fullwidth_bracket_inside_book_mark_with_by_author(rules):
    ident = parse_filename(
        "《反派师兄不想入魔［穿书］》by白鹭爱吃鱼（年下 天作之合 仙侠修真 穿书）.txt", rules
    )
    assert ident.title == "反派师兄不想入魔"
    assert ident.author == "白鹭爱吃鱼"


def test_normalize_ignores_fullwidth_brackets():
    from novelcloud.modules.identify import normalize

    normalized = normalize("非常态［主攻 BDSM］")
    assert "［" not in normalized and "］" not in normalized
