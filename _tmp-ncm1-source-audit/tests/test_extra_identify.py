"""书名尾巴 / 番外误判的回归测试（2026-11-27）。"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules.identify import _clean_title, identify, parse_filename  # noqa: E402
from novelcloud.modules.parsers.base import ParseResult  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402


def _rules() -> RuleStore:
    return RuleStore(Path(tempfile.mkdtemp()) / "rules.json")


def _parse(first: str, last: str, chars: int = 40000, chapters: int = 5) -> ParseResult:
    p = ParseResult()
    p.ok = True
    p.chars = chars
    p.chapter_count = chapters
    p.first_chapter = first
    p.last_chapter = last
    return p


def test_clean_title_strips_completion_and_extra_tail():
    assert _clean_title("重轩 完结+") == "重轩"
    assert _clean_title("某书 完结+番外2") == "某书"
    assert _clean_title("某书 完结+7番外") == "某书"
    assert _clean_title("某书 更19+番外") == "某书"
    assert _clean_title("某书 番外1") == "某书"
    assert _clean_title("美人与家犬们 +6") == "美人与家犬们"


def test_author_after_book_title_is_split_out():
    rules = _rules()
    ident = parse_filename("《先生》涌西 完结 番外2（1v1 现代 年上）.txt", rules)
    assert ident.title == "先生" and ident.author == "涌西"
    ident = parse_filename("《【网王】无限可能》毒毒sama 完结 番外（同人 网王）.txt", rules)
    assert ident.title == "无限可能" and ident.author == "毒毒sama"


def test_main_text_with_extra_at_end_is_not_suspect():
    rules = _rules()
    ident = identify("某书 完结+番外.txt", _parse("第一章", "番外一"), rules)
    assert ident.needs_confirm is False
    assert ident.has_extra is True


def test_pure_extra_no_longer_blocks_confirm():
    rules = _rules()
    ident = identify("某书 番外1.txt", _parse("番外一", "番外二"), rules)
    assert ident.pure_extra is True
    assert ident.needs_confirm is False
    assert ident.has_extra is True


def test_status_in_leading_bracket_is_not_lost():
    rules = _rules()
    ident = parse_filename("[废文 完结+番外全]Daze（1v1）.txt", rules)
    assert ident.title == "Daze" and ident.completion == "已完结"


def test_last_chapter_main_ending_marks_complete():
    rules = _rules()
    ident = identify("某书.txt", _parse("第一章", "第270章 正文完"), rules)
    assert ident.completion == "已完结"


def test_prose_containing_end_word_is_not_complete():
    rules = _rules()
    ident = identify("某书.txt", _parse("第一章", "第三节政治课迈入尾声, 下课铃响。"), rules)
    assert ident.completion == "未知"

