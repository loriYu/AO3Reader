"""文内署名提取单测。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules import byline


def test_author_colon():
    text = "书名：某\n作者：南风入怀\n简介：……"
    assert byline.extract_author_byline(text) == "南风入怀"


def test_author_zhu_line_tail():
    text = "某章正文\n南风入怀 著"
    assert byline.extract_author_byline(text) == "南风入怀"


def test_by_inline():
    text = "某书名 by 南风入怀"
    assert byline.extract_author_byline(text) == "南风入怀"


def test_no_junk_as_author():
    text = "简介：一段文案\n正文：……"
    assert byline.extract_author_byline(text) == ""


def test_empty():
    assert byline.extract_author_byline("") == ""
