"""「书名 BY 作者」写法（含数字/英文/字母开头的笔名）与不闭合书名号的识别。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules.identify import parse_filename  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402


@pytest.fixture()
def rules(tmp_path):
    store = RuleStore(tmp_path / "rules.json")
    store.save()
    return store


@pytest.mark.parametrize("name,title,author", [
    ("《夏夜心动》 BY 77888(小推 现代HE 帅气骑警攻X咸鱼大学生受).txt", "夏夜心动", "77888"),
    ("《月亮跳海》 BY 77888(现代HE 温柔大少爷攻X贫穷卖身受 双性 生子).txt", "月亮跳海", "77888"),
    ("《宿主他是万人迷[系统1]》 by8823 （豪门世家 无限流 系统 快穿）.txt", "宿主他是万人迷", "8823"),
    ("《他只是一个废灵根》 BY w山周(修仙OE NP 绿茶师兄攻).txt", "他只是一个废灵根", "w山周"),
    ("《我是你“姨”》 BY C老板(现代HE 高冷男神攻X沙雕天然弯受 校园).txt", "我是你“姨”", "C老板"),
    ("《一点都不甜》 BY nfkfndj(现代HE 成熟冷淡攻X内敛温吞受 酸甜).txt", "一点都不甜", "nfkfndj"),
])
def test_by_with_space(rules, name, title, author):
    ident = parse_filename(name, rules)
    assert ident.title == title
    assert ident.author == author


def test_by_tight_cn_author(rules):
    ident = parse_filename("你个骗子by白芥子（重生 双重生 古穿今）.txt", rules)
    assert ident.title == "你个骗子"
    assert ident.author == "白芥子"


def test_by_tight_latin_author(rules):
    ident = parse_filename("魅魔的庄园bydnax（异世界）.txt", rules)
    assert ident.title == "魅魔的庄园"
    assert ident.author == "dnax"


def test_english_title_keeps_by(rules):
    """`Stand by Me` 是书名的一部分，不能被拆成作者。"""
    ident = parse_filename("Stand by Me.txt", rules)
    assert "by" in ident.title
    assert not ident.author


def test_unclosed_bracket_inside_book_marks(rules):
    """`《【狼犬》（np、女攻GB…》`：书名是号内第一段，作者在后面照样认。"""
    ident = parse_filename("[完结+1番外]《【狼犬》（np、女攻GB，男产乳，男生子》作者：蔺弋.txt", rules)
    assert ident.title == "狼犬"
    assert ident.author == "蔺弋"
    assert ident.kind == "main"


def test_original_name_tag_does_not_eat_title(rules):
    """号内的「【原名：…（年下）」要当标签丢掉，别并进书名。"""
    ident = parse_filename("[1v1 更174]《【美强惨】双性拳手【原名：被包养的双性拳手（年下）》 作者：鱼浓.txt", rules)
    assert ident.title == "双性拳手"
    assert ident.author == "鱼浓"
    assert ident.update_seq == 174


def test_author_after_unclosed_tag_survives(rules):
    ident = parse_filename("[合集 更52]《愈堕愈快乐【原名：轮番侵犯玩物美人（双性总受）》 作者：热蟒.txt", rules)
    assert ident.title == "愈堕愈快乐"
    assert ident.author == "热蟒"
    assert ident.update_seq == 52


def test_author_after_bracket_tag(rules):
    ident = parse_filename("[np 更84]《在各个世界当B^T【卡卡西总攻】 作者：耽美抱紧我.txt", rules)
    assert ident.title == "在各个世界当B^T"
    assert ident.author == "耽美抱紧我"
    assert ident.update_seq == 84
