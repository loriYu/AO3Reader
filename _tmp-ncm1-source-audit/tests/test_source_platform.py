"""来源平台识别单测：三级匹配 + 别名归一 + 未知留空。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules import source_platform as sp


def test_filename_bracket_hit():
    assert sp.detect_source("[废文 完结]某某.txt") == "废文"


def test_archive_name_hit():
    assert sp.detect_source("", "海棠文包.zip") == "海棠"


def test_body_tail_watermark_hit():
    assert sp.detect_source("某某.txt", "", "正文开头", "作者专栏见 Lofter") == "Lofter"


def test_alias_popobo():
    assert sp.detect_source("", "啵啵整理.zip") == "Popo"


def test_unknown_returns_empty():
    assert sp.detect_source("某本.txt", "", "简介", "结尾") == ""


def test_no_guess_by_genre():
    # 题材词不作为平台判据
    assert sp.detect_source("ABO 甜文.txt") == ""
