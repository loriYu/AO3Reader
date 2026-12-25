r"""作者解析的两个老坑：

1. 文件头写成「作者：」（名字空着）、下一行「简介：」——以前 `\s*` 跨行，
   整本被记成作者「简介：」，列表的「来源」列全是「简介：」。
2. 资源包命名 `【晋江独家】《书名》主角A主角B.txt`——书名号后面那串是角色名，
   以前整串并进书名（风曾听见他声音虞卿欢裴屿）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules.identify import author_from_body, parse_filename  # noqa: E402
from novelcloud.modules.parsers.txt import parse_txt  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402


@pytest.fixture(scope="module")
def rules(tmp_path_factory):
    return RuleStore(tmp_path_factory.mktemp("rules") / "rules.json")


BODY = "rainy day\n作者：\n简介：\n　　到春天里去\n"
BODY_OK = "测试之书\n作者：测试作者\n简介：随便写点\n"


def test_empty_author_line_does_not_eat_next_line(tmp_path):
    path = tmp_path / "书.txt"
    path.write_bytes(BODY.encode("utf-8"))
    result = parse_txt(path)
    assert result.meta_author == ""


def test_normal_author_still_parsed(tmp_path):
    path = tmp_path / "书2.txt"
    path.write_bytes(BODY_OK.encode("utf-8"))
    result = parse_txt(path)
    assert result.meta_author == "测试作者"


def test_author_from_body_ignores_summary_label():
    assert author_from_body("作者：\n简介：正文第一段") == ""
    assert author_from_body("作者：测试作者\n简介：正文") == "测试作者"


@pytest.mark.parametrize("name,title", [
    ("【晋江独家】《风曾听见他声音》虞卿欢裴屿.txt", "风曾听见他声音"),
    ("【晋江独家】《十朝深情遇南墙》席承晏陆思冉.txt", "十朝深情遇南墙"),
    ("十朝深情遇南墙席承晏陆思冉 - 简介：.txt", "十朝深情遇南墙席承晏陆思冉"),
])
def test_book_title_tail_names_not_glued(rules, name, title):
    ident = parse_filename(name, rules)
    assert ident.title == title, ident
    assert ident.author == "", ident
