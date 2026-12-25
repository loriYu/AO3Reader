"""本包专用文件名规则：清洗模式和命名分组模式。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules.identify import parse_filename, validate_name_rule  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402


@pytest.fixture()
def rules(tmp_path):
    return RuleStore(tmp_path / "rules.json")


def test_capture_title_author_status(rules):
    rule = {
        "mode": "capture",
        "pattern": r"^\[(?P<status>[^\]]+)\](?P<author>[^《]+)《(?P<title>[^》]+)》",
    }
    ident = parse_filename("[完结]某人《某某书》.txt", rules, name_rule=rule)
    assert ident.title == "某某书"
    assert ident.author == "某人"
    assert ident.completion == "已完结"
    assert ident.title_source == "本包正则"


def test_capture_update_seq(rules):
    rule = {
        "mode": "capture",
        "pattern": r"^(?P<title>[^【]+)【(?P<status>连载) 更(?P<update_seq>\d+)】",
    }
    ident = parse_filename("长书名【连载 更12】.txt", rules, name_rule=rule)
    assert ident.title == "长书名"
    assert ident.update_seq == 12
    assert ident.completion == "未完结"


def test_clean_then_normal_parse(rules):
    rule = {"mode": "clean", "pattern": r"^【[^】]+】", "replacement": ""}
    ident = parse_filename("【某扫文组】三体 - 刘慈欣【精校版】.txt", rules, name_rule=rule)
    assert ident.title == "三体"
    assert ident.author == "刘慈欣"
    assert "精校版" in ident.version_tags


def test_capture_requires_title_group(rules):
    ok, message = validate_name_rule({"mode": "capture", "pattern": r"^(?P<author>.+)$"})
    assert not ok
    assert "title" in message


def test_invalid_regex_is_rejected(rules):
    ok, message = validate_name_rule({"mode": "clean", "pattern": r"([", "replacement": ""})
    assert not ok
    assert "正则" in message
