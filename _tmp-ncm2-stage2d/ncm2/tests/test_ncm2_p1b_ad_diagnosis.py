"""NCM2-P1-B 广告识别与诊断测试（C 组 + G1 幂等 + F1 边界输入）。

对应验收项：
- C1：书头广告识别及停止边界；
- C2：正文广告规则族；
- C3：高 / 低置信度分类；
- C4：简介广告识别及不足 6 字边界；
- C5：诊断结果结构与只读性；
- G1：重复诊断结果一致；
- F1：空 / 空白 / 非法输入安全默认。
"""

from __future__ import annotations

import pytest

from ncm2.rules import ad_diagnosis, adlexicon


# ---- C1 书头识别与停止边界 ----

def test_c1_head_ad_detected_and_stops_at_plot_line():
    text = (
        "本书由本站整理上传\n"
        "这是一段超过三十个字的正常剧情描述内容，用来触发停止边界，不再继续向下扫描。\n"
        "QQ群：123456789\n"
    )
    issues = ad_diagnosis.diagnose_head(text)
    assert len(issues) == 1
    assert issues[0]["rule"] in ("head_label", "head_ad")
    # 第三行谐音群号不得越过第二行长句剧情行被扫到。
    assert not any("123456789" in i["line"] for i in issues)


def test_c1_head_plain_line_stops_scan():
    issues = ad_diagnosis.diagnose_head("来源：某站\n一段普通正文剧情，没有任何广告信号。\n微信：abc12345")
    assert len(issues) == 1


# ---- C2 正文规则族 ----

def test_c2_nav_rule():
    assert ad_diagnosis.match_body_rule("返回目录 回到目录") == "nav"


def test_c2_signoff_rule():
    assert ad_diagnosis.match_body_rule("整理者：某某校对组") == "signoff"


def test_c2_homophone_rule():
    assert ad_diagnosis.match_body_rule("QQ群：123456789") == "homophone"


def test_c2_strong_rule():
    assert ad_diagnosis.match_body_rule("本书由本站提供下载") == "strong"


def test_c2_market_rule():
    assert ad_diagnosis.match_body_rule("新文已开，求预收求收藏") == "market"


def test_c2_author_note_label_kept():
    assert ad_diagnosis.match_body_rule("【作者有话说】今天先更到这里") is None


def test_c2_plot_sentence_not_dropped():
    long_plot = "沈青梧穿成了配角，她看着镜子里陌生的脸，心里叹了一口气，决定先好好活下去，不再纠结过去。"
    assert ad_diagnosis.match_body_rule(long_plot) is None


# ---- C3 置信度分类 ----

def test_c3_high_confidence_rules():
    high = {"strong", "homophone", "signoff"}
    body = "本书由本站提供下载\nQQ群：123456789\n整理者：某某校对组"
    for issue in ad_diagnosis.diagnose_body(body):
        if issue["rule"] in high:
            assert issue["confidence"] == "high"


def test_c3_low_confidence_rules():
    body = "返回目录 回到目录\n新文已开，求预收求收藏"
    for issue in ad_diagnosis.diagnose_body(body):
        if issue["rule"] in {"nav", "market"}:
            assert issue["confidence"] == "low"


# ---- C4 简介诊断与 6 字边界 ----

def test_c4_summary_ad_sentence_flagged():
    result = ad_diagnosis.diagnose_summary("欢迎加入资源群：123456789，后续精彩剧情敬请期待。")
    assert result["suspected_ad"] is True
    assert result["ad_sentences"]


def test_c4_summary_short_below_six_chars():
    result = ad_diagnosis.diagnose_summary("推广")
    assert result["insufficient_length"] is True
    assert result["cleaned_suggestion"] == ""


def test_c4_summary_empty():
    result = ad_diagnosis.diagnose_summary("")
    assert result["suspected_ad"] is False
    assert result["ad_sentences"] == []
    assert result["insufficient_length"] is False


# ---- C5 诊断结构与只读性 ----

def test_c5_issue_fields_present():
    body = "返回目录\n普通正文剧情内容，角色在街边散步。"
    issues = ad_diagnosis.diagnose_body(body)
    for issue in issues:
        assert {"line_no", "rule", "confidence", "line", "context"} <= set(issue)


def test_c5_diagnosis_does_not_mutate_input():
    body = "本书由本站提供下载\n另一行普通正文，写着角色在公园散步看风景。"
    snapshot = body
    ad_diagnosis.diagnose_body(body)
    ad_diagnosis.diagnose_head(body)
    ad_diagnosis.diagnose_summary("欢迎加群：123456789")
    assert body == snapshot


# ---- G1 幂等：重复诊断结果一致 ----

def test_g1_repeated_diagnosis_identical():
    body = "返回目录 回到目录\nQQ群：123456789\n一段普通正文剧情，写着角色在街边散步。"
    first = ad_diagnosis.diagnose_body(body)
    for _ in range(3):
        assert ad_diagnosis.diagnose_body(body) == first
    first_head = ad_diagnosis.diagnose_head(body)
    for _ in range(3):
        assert ad_diagnosis.diagnose_head(body) == first_head


# ---- F1 空 / 空白 / 非法输入 ----

def test_f1_empty_and_blank_inputs():
    assert ad_diagnosis.diagnose_body("") == []
    assert ad_diagnosis.diagnose_body("   ") == []
    assert ad_diagnosis.diagnose_head("") == []
    empty = ad_diagnosis.diagnose_summary("")
    assert empty["suspected_ad"] is False
    assert ad_diagnosis.match_body_rule("") is None


def test_f1_whitespace_only_lines_ignored():
    issues = ad_diagnosis.diagnose_body("\n\n   \n")
    assert issues == []
