"""手工广告词表 + 广告段自动生成规则。"""
from __future__ import annotations

import re

from novelcloud.modules import adlexicon
from novelcloud.modules import ad_gen
from novelcloud.modules.adclean import clean_summary, is_ad_line
from novelcloud.modules.completion_scan import is_junk_line
from novelcloud.modules.rules import RuleStore


def setup_function(_):
    adlexicon.set_extra_ad_keywords([])
    adlexicon.set_extra_ad_patterns([])


def teardown_function(_):
    adlexicon.set_extra_ad_keywords([])
    adlexicon.set_extra_ad_patterns([])


# ---------- 自动生成 ----------

def test_generate_rule_keeps_chinese_anchor_and_matches_original():
    raw = "欢迎加入资源一群：192605260，每日同步追更，网址 www.example.com"
    result = ad_gen.generate_ad_rule(raw)
    assert result["ok"] is True
    assert result["pattern"]
    assert re.search(result["pattern"], raw, re.I)
    # 中文话术被保留为锚点
    assert "资源" in result["pattern"]


def test_generate_rule_falls_back_when_only_variables():
    raw = "192605260  www.example.com  12345"
    result = ad_gen.generate_ad_rule(raw)
    assert result["ok"] is False
    assert result["pattern"] == ""
    assert result["keyword"] == ""


# ---------- 词表命中 ----------

def test_keyword_hit_is_case_insensitive_substring():
    adlexicon.set_extra_ad_keywords(["神秘广告站"])
    assert adlexicon.hit_extra_ad("详情见神秘广告站")
    assert adlexicon.hit_extra_ad("神秘广告站")
    assert not adlexicon.hit_extra_ad("他推开门走了出去")


def test_custom_pattern_hit():
    adlexicon.set_extra_ad_patterns([r"加\s*[vV微]\s*信\w+"])
    assert adlexicon.hit_extra_ad("看小说加v信abc123进群")
    assert not adlexicon.hit_extra_ad("主角离开了城市")


# ---------- 接入清洗链路 ----------

def test_is_ad_line_recognises_custom_keyword():
    adlexicon.set_extra_ad_keywords(["神秘广告站"])
    assert is_ad_line("神秘广告站 书友整理发布")
    assert not is_ad_line("她默默收好信，推门走了出去。")


def test_is_junk_line_recognises_custom_keyword():
    adlexicon.set_extra_ad_keywords(["神秘广告站"])
    assert is_junk_line("神秘广告站 资源持续更新")


def test_clean_summary_drops_custom_ad_sentence():
    adlexicon.set_extra_ad_keywords(["神秘广告站"])
    summary = "一个关于复仇的故事。神秘广告站，每日同步追更。主角最终离开。"
    cleaned, changed = clean_summary(summary)
    assert changed
    assert "神秘广告站" not in cleaned
    assert "复仇" in cleaned and "离开" in cleaned


# ---------- RuleStore 持久化 ----------

def test_ad_keyword_store_roundtrip(tmp_path):
    store = RuleStore(tmp_path / "rules.json")
    assert store.add_ad_keyword("神秘广告站")
    assert not store.add_ad_keyword("神秘广告站")  # 去重
    assert store.add_ad_keyword("笔趣阁")

    reloaded = RuleStore(tmp_path / "rules.json")
    assert "神秘广告站" in reloaded.ad_keywords
    assert "笔趣阁" in reloaded.ad_keywords

    assert store.remove_ad_keyword("神秘广告站")
    reloaded2 = RuleStore(tmp_path / "rules.json")
    assert "神秘广告站" not in reloaded2.ad_keywords
