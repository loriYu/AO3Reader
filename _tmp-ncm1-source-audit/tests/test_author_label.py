"""作者前缀写法：「作家：」「著者：」「著：」「原著：」都要认，作者名后的英文尾巴别污染书名。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules.identify import parse_filename  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402


@pytest.fixture(scope="module")
def rules(tmp_path_factory):
    return RuleStore(tmp_path_factory.mktemp("rules") / "rules.json")


@pytest.mark.parametrize("name,title,author", [
    ("[完结蛋全]《摇光》 作家：夏有桃杏.txt", "摇光", "夏有桃杏"),
    ("《摇光》作家：夏有桃杏.txt", "摇光", "夏有桃杏"),
    ("摇光 作家： 夏有桃杏（完结 甜文）.txt", "摇光", "夏有桃杏"),
    ("《摇光》 著者：夏有桃杏.txt", "摇光", "夏有桃杏"),
    ("《摇光》 著：夏有桃杏.txt", "摇光", "夏有桃杏"),
    ("《摇光》 原著：夏有桃杏.txt", "摇光", "夏有桃杏"),
    ("《摇光》 原作者：夏有桃杏.txt", "摇光", "夏有桃杏"),
    ("《摇光》作者：夏有桃杏.txt", "摇光", "夏有桃杏"),
    # 从网盘/论坛导出的「丨分类丨书名作者∶xx」：竖线是 U+4E38，冒号是 U+2236
    ("丨近代现代丨《默脉》作者∶木更木更静水边.txt", "默脉", "木更木更静水边"),
    ("|BL同人 | 《大宋第一衙内》作者：素衣渡江.txt", "大宋第一衙内", "素衣渡江"),
    ("｜玄幻灵异｜纸活作者∶怀愫.txt", "纸活", "怀愫"),
    # 竖排冒号 U+FE30（︰）：网盘导出常见，旧版整条漏拆、作者落「未知」
    ("《穿越成一只雌虫后》作者︰白絮沉.txt", "穿越成一只雌虫后", "白絮沉"),
    ("穿越成一只雌虫后作者︰白絮沉.txt", "穿越成一只雌虫后", "白絮沉"),
    # 用半角/全角分号代替冒号
    ("《开局断绝关系，真少爷靠捉鬼成仙》作者;柳复生.txt", "开局断绝关系，真少爷靠捉鬼成仙", "柳复生"),
    ("《首席哨兵非要当我ATM》作者；戮诗.txt", "首席哨兵非要当我ATM", "戮诗"),
    # 作者名后面挂着一截英文短尾（旧版会把 HD 吞进书名）
    ("《捡起梅花（抹布 HC 改造双性）》作者：一枝 HD.txt", "捡起梅花", "一枝"),
])
def test_author_labels(rules, name, title, author):
    ident = parse_filename(name, rules)
    assert ident.title == title, ident
    assert ident.author == author, ident


def test_writer_label_keeps_update_seq(rules):
    ident = parse_filename("[1v1 更12]《契约情敌（ABO）》 作家：keyi.txt", rules)
    assert ident.update_seq == 12
    assert ident.author == "keyi"
    assert ident.completion == "未完结"


@pytest.mark.parametrize("name,title,author", [
    # 空格当冒号的写法（待确认里「作者 待你长发及腰」就是这么漏掉的）
    ("[更59]《高冷情敌成了我的老攻？！》作者 待你长发及腰（GL百合ABO1v1）.txt",
     "高冷情敌成了我的老攻？！", "待你长发及腰"),
    ("[更43]《跟女朋友的姐姐睡了》作者 绾绾（GL百合1v1）.txt",
     "跟女朋友的姐姐睡了", "绾绾"),
    ("摇光 作者 夏有桃杏.txt", "摇光", "夏有桃杏"),
])
def test_author_label_with_space_instead_of_colon(rules, name, title, author):
    ident = parse_filename(name, rules)
    assert ident.title == title, ident
    assert ident.author == author, ident


def test_pipe_category_prefix_without_author(rules):
    ident = parse_filename("|穿越重生 | 重生成Omega后所有人争着要娶.txt", rules)
    assert ident.title == "重生成Omega后所有人争着要娶"
    assert ident.author == ""
