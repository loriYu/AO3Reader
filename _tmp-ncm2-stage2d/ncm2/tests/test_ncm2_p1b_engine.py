"""NCM2-P1-B 规则引擎纯函数测试（B 组 + F 组异常隔离）。

对应验收项：
- B1：按 (priority, id) 稳定排序；
- B2：命中 / 不命中 / 边界括号样本；
- B3：超长文本截断保护；
- B4：正则合法性与 ReDoS 检查；
- B5：章节标题识别边界；
- F1：空 / 空白 / 非法输入安全默认；
- F2：单条规则异常隔离，不拖垮整批；
- F3：规则缺失 / 损坏；
- F4：重入与确定性（纯函数无共享可变状态）。
"""

from __future__ import annotations

import pytest

from ncm2.rules import constants, engine


# ---- B1 排序 ----

def test_b1_enabled_rules_sorted_by_priority_then_id():
    rules = [
        {"id": "r_b", "target": "filename", "enabled": True, "priority": 20, "pattern": "x", "replacement": ""},
        {"id": "r_a", "target": "filename", "enabled": True, "priority": 10, "pattern": "x", "replacement": ""},
        {"id": "r_c", "target": "filename", "enabled": True, "priority": 10, "pattern": "x", "replacement": ""},
    ]
    ordered = engine.enabled_rules(rules, "filename")
    assert [r["id"] for r in ordered] == ["r_a", "r_c", "r_b"]


def test_b1_disabled_rule_excluded():
    rules = [
        {"id": "r_off", "target": "filename", "enabled": False, "priority": 1, "pattern": "x", "replacement": ""},
        {"id": "r_on", "target": "filename", "enabled": True, "priority": 1, "pattern": "x", "replacement": ""},
    ]
    ordered = engine.enabled_rules(rules, "filename")
    assert [r["id"] for r in ordered] == ["r_on"]


def test_b1_target_all_or_none_target_included():
    rules = [
        {"id": "r_all", "target": "all", "enabled": True, "priority": 1, "pattern": "x", "replacement": ""},
        {"id": "r_none", "target": None, "enabled": True, "priority": 1, "pattern": "x", "replacement": ""},
        {"id": "r_chapter", "target": "chapter", "enabled": True, "priority": 1, "pattern": "x", "replacement": ""},
    ]
    ids = [r["id"] for r in engine.enabled_rules(rules, "filename")]
    assert "r_all" in ids and "r_none" in ids
    assert "r_chapter" not in ids


# ---- B2 命中 / 不命中 ----

def test_b2_filename_site_suffix_removed():
    out = engine.apply("某书名www.example.com", target="filename")
    assert "www.example.com" not in out
    assert "某书名" in out


def test_b2_genre_bracket_head_removed():
    out = engine.apply("【快穿】攻略对象都是深井冰", target="filename")
    assert "【快穿】" not in out


def test_b2_plain_title_untouched():
    title = "默脉"
    assert engine.apply(title, target="filename") == title


def test_b2_chapter_space_rule_normalizes_fullwidth():
    out = engine.apply("第 １２３ 章", target="chapter")
    # NCM1 该规则 replacement 为 \1\2\3，只规整章号两侧空格，不做全角→半角转写。
    assert " " not in out
    assert "第１２３章" in out


# ---- B3 截断保护 ----

def test_b3_max_len_tail_preserved():
    tail = "尾部保留内容"
    text = "书名前缀" + "中" * 300 + tail
    out = engine.apply(text, target="filename", max_len=100)
    assert out.endswith(tail)
    assert len(out) == len(text)


# ---- B4 正则合法性 / ReDoS ----

def test_b4_empty_pattern_rejected():
    ok, msg = engine.check_pattern("")
    assert not ok and "不能为空" in msg


def test_b4_too_long_pattern_rejected():
    ok, msg = engine.check_pattern("a" * 301)
    assert not ok and "过长" in msg


def test_b4_syntax_error_rejected():
    ok, _ = engine.check_pattern("([")
    assert not ok


def test_b4_redos_risk_rejected():
    ok, msg = engine.check_pattern("(a+)+")
    assert not ok and "灾难性回溯" in msg


def test_b4_valid_pattern_accepted():
    ok, _ = engine.check_pattern(r"\d+")
    assert ok


# ---- B5 章节标题边界 ----

@pytest.mark.parametrize(
    "line, expected",
    [
        ("第一章 穿越", True),
        ("第123章 标题", True),
        ("Chapter 1", True),
        ("番外", True),
        ("今天天气不错，我们去逛街吧。", False),
        ("1.1万收藏背刺主角后", False),
    ],
)
def test_b5_chapter_line_boundary(line, expected):
    assert engine.is_chapter_line(line) is expected


# ---- F1 空 / 空白 / 非法输入 ----

def test_f1_empty_text_returns_as_is():
    assert engine.apply("", target="filename") == ""
    assert engine.apply("   ", target="filename") == "   "


def test_f1_none_safe_default():
    assert engine.apply(None, target="filename") is None  # type: ignore[arg-type]
    assert engine.classify("") is None
    assert engine.is_chapter_line("") is False


# ---- F2 单规则异常隔离 ----

def test_f2_broken_rule_does_not_break_others():
    rules = [
        {"id": "r_bad", "target": "filename", "enabled": True, "priority": 1, "pattern": "([", "replacement": ""},
        {"id": "r_ok", "target": "filename", "enabled": True, "priority": 2,
         "pattern": r"www\.[A-Za-z0-9.]+", "replacement": ""},
    ]
    out = engine.apply("www.example.com 书名", target="filename", rules=rules)
    assert "www.example.com" not in out


# ---- F3 规则缺失 / 损坏 ----

def test_f3_malformed_rules_do_not_crash():
    rules = [{}, {"id": "r_no_pattern", "target": "filename", "enabled": True}]
    out = engine.apply("书名", target="filename", rules=rules)
    assert out == "书名"


# ---- F4 重入 / 确定性 ----

def test_f4_repeated_calls_deterministic():
    sample = "【快穿】某书名www.example.com 完结 精校版"
    first = engine.apply(sample, target="filename")
    for _ in range(5):
        assert engine.apply(sample, target="filename") == first


def test_classify_lexicon_categories():
    # 词典按 version → status → quality 顺序遍历；"完结 精校版" 先命中 version 词。
    assert engine.classify("精校版") == "version"
    assert engine.classify("无广告") == "quality"
    assert engine.classify("完结") == "status"
    assert engine.classify("无关词") is None
