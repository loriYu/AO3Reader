"""总规则里的题材方括号与收藏前缀清理。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules.rules import RuleStore, check_pattern, DEFAULT_RULES  # noqa: E402


def test_bracket_genre_tags_are_removed(tmp_path):
    rules = RuleStore(tmp_path / "rules.json")
    cases = {
        "和主神结仇后【快穿】": "和主神结仇后",
        "恋爱游戏【娱乐圈】": "恋爱游戏",
        "龙傲天他是个gay！【穿书】": "龙傲天他是个gay！",
        "【快穿】攻略对象都是深井冰": "攻略对象都是深井冰",
        "【向哨】身心": "身心",
        "【哨向】身心": "身心",
        "和主神结仇后〔快穿〕": "和主神结仇后",
        "〔娱乐圈〕恋爱游戏": "恋爱游戏",
        "〔向哨〕身心": "身心",
    }
    for old, expected in cases.items():
        assert rules.apply(old, target="filename") == expected


def test_unknown_bracket_and_version_tag_are_kept(tmp_path):
    rules = RuleStore(tmp_path / "rules.json")
    assert rules.apply("【综英美】蝙蝠搭档", target="filename") == "【综英美】蝙蝠搭档"
    assert rules.apply("书名【精校版】", target="filename") == "书名【精校版】"


def test_favorites_prefix_and_genre_together(tmp_path):
    rules = RuleStore(tmp_path / "rules.json")
    assert rules.apply("8万收藏 + 恋爱游戏【娱乐圈】", target="filename") == "恋爱游戏"


def test_default_rule_patterns_within_length_limit():
    for rule in DEFAULT_RULES:
        assert check_pattern(rule["pattern"])[0], rule["id"]
