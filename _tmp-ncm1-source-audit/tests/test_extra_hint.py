"""疑似独立番外：三条证据都成立才提示；(番外) 后缀只给「纯番外」。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules.identify import (  # noqa: E402
    EXTRA_HINT_MAX_CHARS,
    extra_hint,
    identify,
)
from novelcloud.modules.naming import build_name  # noqa: E402
from novelcloud.modules.parsers.base import ParseResult  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402


@pytest.fixture(scope="module")
def rules(tmp_path_factory):
    return RuleStore(tmp_path_factory.mktemp("rules") / "rules.json")


def make_parse(chars: int, chapters: int, first: str = "", last: str = "") -> ParseResult:
    parse = ParseResult(fmt="txt", ok=True)
    parse.chars = chars
    parse.chapter_count = chapters
    parse.first_chapter = first
    parse.last_chapter = last
    return parse


@pytest.mark.parametrize("name", [
    "折枝 番外1 - 某人.txt",
    "折枝 番外 - 某人.txt",
    "番外 春宵一刻 - 某人.txt",
    "折枝 外传 3 - 某人.txt",
])
def test_short_extra_is_not_blocked(rules, name):
    # 纯番外：首末章都是番外 → 加（番外）后缀；但不再拦确认（用户不在意番外）
    ident = identify(name, make_parse(12000, 6, "番外一", "番外六"), rules, "txt")
    assert ident.suspect_extra is True, name
    assert ident.pure_extra is True
    assert ident.needs_confirm is False
    assert ident.kind == "main"
    out = build_name(ident.title, ident.author, ident.version_tags, ident.kind, "txt", extra_suffix="番外")
    assert "（番外）" not in out, "形态标注不进文件名"
    assert out.endswith(".txt"), out


def test_extra_with_body_gets_no_suffix(rules):
    ident = identify("折枝 番外1 - 某人.txt", make_parse(12000, 6, "第一章 归途", "番外一"), rules, "txt")
    assert ident.suspect_extra is True
    assert ident.pure_extra is False, "首章是正文，说明这份带正文"
    out = build_name(ident.title, ident.author, ident.version_tags, ident.kind, "txt")
    assert "（番外）" not in out


@pytest.mark.parametrize("name,chars,chapters", [
    ("折枝 番外 - 某人.txt", EXTRA_HINT_MAX_CHARS + 5000, 80),
    ("番外合集 - 某人.txt", 12000, 6),
    ("折枝全集 - 某人.txt", 12000, 6),
    ("折枝 - 某人.txt", 12000, 6),
    ("折枝 番外阅读笔记 - 某人.txt", 12000, 6),
])
def test_not_flagged(rules, name, chars, chapters):
    ident = identify(name, make_parse(chars, chapters, "番外一", "番外二"), rules, "txt")
    assert ident.suspect_extra is False, name
    out = build_name(ident.title, ident.author, ident.version_tags, ident.kind, "txt")
    assert "（番外）" not in out, out


def test_extra_hint_empty_without_extra_word():
    assert extra_hint("普通书名 - 作者.txt", make_parse(9000, 5)) == ""
