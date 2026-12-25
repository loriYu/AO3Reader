"""旧版「未识别_」前缀与书名号兜底：重识别别把书名切成「未识别」三个字。"""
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
    # 前缀是历史导入失败时留下的标记，不是书名（不剥的话下划线被当分隔符，书名只剩「未识别」）
    ("未识别_[1v1 完结]《【彩虹六号乙女向】【LionX你】》作者：珊瑚.txt",
     "【彩虹六号乙女向】【LionX你】", "珊瑚"),
    ("未识别_[完结《标记覆盖》作者：mnbvcxz（1v1 ABO）.txt",
     "标记覆盖", "mnbvcxz"),
    ("未识别_[更22]《-排-污-管-妙妙屋》作者：桂花肉铺卖肉的（故事集）.txt",
     "排-污-管-妙妙屋", "桂花肉铺卖肉的"),
    ("未识别_《傻了吧，爷会飞！》作者：打僵尸（异能 打脸 无脑爽文）.txt",
     "傻了吧，爷会飞！", "打僵尸"),
    ("未识别_某某.txt", "某某", ""),
])
def test_unrecognized_prefix_is_a_marker_not_title(rules, name, title, author):
    ident = parse_filename(name, rules)
    assert ident.title == title
    assert ident.author == author


def test_book_mark_only_as_fallback(rules):
    # 书名号里带标签时照常剥标签，别把 [末世] 一起留在书名里
    ident = parse_filename("《远古入侵[末世]》by痴嗔本真（强强 情有独钟 末世 爽文）.txt", rules)
    assert ident.title == "远古入侵"
    assert ident.author == "痴嗔本真"
