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

from concurrent.futures import ThreadPoolExecutor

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


# ---- 额外词上下文隔离（显式传参，无全局状态）----

def test_extra_keywords_isolated_per_call():
    """注入词 A 的会话不影响未注入会话；词 B 会话不污染词 A 会话。"""
    kw_a = adlexicon.clean_extra_keywords(["QQ群"])
    kw_b = adlexicon.clean_extra_keywords(["微信导流"])
    text_a, text_b = "欢迎加入QQ群聊", "公众号微信导流请关注"

    assert adlexicon.hit_extra_ad(text_a, kw_a) is True
    assert adlexicon.hit_extra_ad(text_a, kw_b) is False
    assert adlexicon.hit_extra_ad(text_b, kw_b) is True
    assert adlexicon.hit_extra_ad(text_b, kw_a) is False
    # 不传上下文回到默认空判定，模块内不残留上一次注入词。
    assert adlexicon.hit_extra_ad(text_a) is False
    assert adlexicon.hit_extra_ad(text_b) is False


def test_extra_keywords_concurrent_isolation():
    """并发诊断携带各自额外词，结果互不污染。"""
    kw_a = adlexicon.clean_extra_keywords(["群号六六六"])
    kw_b = adlexicon.clean_extra_keywords(["引流暗号幺幺零"])
    body_a = "请加群号六六六获取资源"
    body_b = "凭引流暗号幺幺零进群"

    def run(body, kw):
        return ad_diagnosis.diagnose_body(body, extra_ad_keywords=kw)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda arg: run(*arg), [(body_a, kw_a), (body_b, kw_b), (body_a, kw_b), (body_b, kw_a)]))

    a_hit_b = any(i["rule"] == "extra" and "六六六" in i["line"] for i in results[0])
    b_hit_a = any(i["rule"] == "extra" and "幺幺零" in i["line"] for i in results[1])
    assert a_hit_b and b_hit_a
    # 交叉会话：body_a 不带 B 词命中，body_b 不带 A 词命中。
    assert not any(i["rule"] == "extra" for i in results[2])
    assert not any(i["rule"] == "extra" for i in results[3])


# ---- 书头纯符号行识别（对齐 NCM1 is_ad_line / _symbol_ratio）----

def test_symbol_ratio_matches_ncm1():
    assert ad_diagnosis._symbol_ratio("") == 0.0
    assert ad_diagnosis._symbol_ratio("第一章 风起") < 0.5
    assert ad_diagnosis._symbol_ratio("★☆⊹⊱─────⊹⊱☆★") > 0.5


def test_head_symbol_deco_detected():
    issues = ad_diagnosis.diagnose_head("★☆⊹⊱─────⊹⊱☆★\n本书由本站整理上传")
    assert issues[0]["rule"] == "symbol_deco"
    assert issues[0]["confidence"] == "high"


def test_head_symbol_deco_rejects_normal_lines():
    """正常章节装饰 / 章节标题 / 普通剧情不误判为纯符号广告。"""
    assert ad_diagnosis._head_rule("第一章 风起") is None
    assert ad_diagnosis._head_rule("风起时") is None
    assert ad_diagnosis._head_rule("沈青梧穿过街口，买了一串糖葫芦。") is None
    # 含少量标点的正常短句不以符号比例判广告。
    assert ad_diagnosis._head_rule("你好，世界！") is None


def test_head_symbol_deco_keeps_stop_boundary():
    """纯符号行之后遇到长句剧情行仍遵守停止边界。"""
    text = "★☆⊹⊱─────☆★\n这是一段超过三十个字的正常剧情描述内容，用来触发停止边界，不再继续扫描。\n微信：abc12345"
    issues = ad_diagnosis.diagnose_head(text)
    assert len(issues) == 1
    assert issues[0]["rule"] == "symbol_deco"


# ---- 简介 changed 语义（对齐 NCM1 clean_summary 短路口径）----

def test_summary_changed_empty_summary():
    result = ad_diagnosis.diagnose_summary("")
    assert result["changed"] is False
    assert result["insufficient_length"] is False
    assert result["suspected_ad"] is False


def test_summary_changed_plain_summary_no_change():
    plain = "沈青梧穿成了配角，决定先好好活下去，不再纠结过去。"
    result = ad_diagnosis.diagnose_summary(plain)
    assert result["suspected_ad"] is False
    # 无删除、无裁剪：短路口径下 changed=False（尾标点规整不视为改动）。
    assert result["changed"] is False
    assert "沈青梧" in result["cleaned_suggestion"]


def test_summary_changed_short_ad_below_six_chars():
    result = ad_diagnosis.diagnose_summary("推广")
    assert result["insufficient_length"] is True
    assert result["cleaned_suggestion"] == ""
    assert result["changed"] is True


def test_summary_changed_whole_ad_sentence_dropped():
    result = ad_diagnosis.diagnose_summary("本书由本站整理上传，无广告弹窗。")
    assert result["suspected_ad"] is True
    assert result["insufficient_length"] is True
    assert result["cleaned_suggestion"] == ""
    assert result["changed"] is True


def test_summary_changed_clipped_ad_keeps_plot():
    result = ad_diagnosis.diagnose_summary("优惠券都有，沈青梧穿成女配后努力活下去。")
    assert result["suspected_ad"] is True
    assert result["changed"] is True
    assert "沈青梧" in result["cleaned_suggestion"]


def test_summary_changed_author_note_dropped():
    result = ad_diagnosis.diagnose_summary("新文已开，求预收求收藏。")
    assert result["suspected_ad"] is True
    assert result["changed"] is True


# ---- P2 简介前缀站点元信息剥离（对齐 NCM1 adclean._PREFIX_PATTERNS / strip_meta_prefix）----

# NCM1 固定版本 eaa3665830a91b8944e3c68ff9f96152f7ec4eb4 中 strip_meta_prefix 的真实输出。
# 正向样例逐条触发对应前缀规则；预期值由 NCM1 快照真实实现跑取，不按文档手写。
_PREFIX_POSITIVE_CASES = [
    # 1. [标签] / ［标签］ / 【标签】短括号
    ("rule1", "[标签]正文内容", "正文内容"),
    # 2. 《书名》后接作者或括号标记（前瞻走括号分支，连短括号一并被后续规则剥掉）
    ("rule2", "《书名》[标签]正文", "正文"),
    # 3. 作者：xxx（逗号打断贪婪，正文保留）
    ("rule3", "作者：张三，正文剧情", "正文剧情"),
    # 4. 平台名 + 日期 + 完结状态
    ("rule4", "番茄 2024/5/12 正文剧情", "正文剧情"),
    # 5. 评分 / 字数 / 章节 / 收藏 / 点击 / 推荐 统计键
    ("rule5", "评分：9.2 正文剧情", "正文剧情"),
    # 6. 日期段前瞻晋江VIP（规则7 会把后续无空格标记串一并吃掉，NCM1 既有行为）
    ("rule6", "2024/5 晋江VIP 正文剧情", ""),
    # 7. 晋江VIP 标记串（同上，NCM1 既有贪婪行为）
    ("rule7", "晋江VIP 正文剧情", ""),
    # 8. 本书名称 / 本书作者，剥到下一个标签为止
    ("rule8", "本书作者：某某 本书简介：正文剧情", "正文剧情"),
    # 9. 总书评数 / 收藏数 / 营养液 / 积分等统计行
    ("rule9", "营养液数：88 正文剧情", "正文剧情"),
    # 10. 本书简介 / 作品简介 / 本文文案 / 备注 标签
    ("rule10", "作品简介：正文剧情", "正文剧情"),
    # 11. 文案 / 内容简介 / 简介 标签
    ("rule11", "内容简介：正文剧情", "正文剧情"),
    # 12. 含新文 / 完结 / 收藏 / 入V / 预收 的长方括号
    ("rule12", "【新文】正文剧情", "正文剧情"),
    # 13. 14 字以内短方括号
    ("rule13", "【短标签】正文剧情", "正文剧情"),
    # 14. 含题材词的长方括号标签串
    ("rule14", "【主受 强强】正文剧情", "正文剧情"),
    # 15. 开头分隔符串
    ("rule15", "，、。正文剧情", "正文剧情"),
    # 规则 2 作者前瞻分支：《书名》后接「作者：」再剥作者行
    ("rule2-author", "《书名》作者：张三，正文剧情", "正文剧情"),
    # 规则 4 其余平台 / 完结状态分支
    ("rule4-haitang", "海棠 2024-5-12 连载中 正文剧情", "正文剧情"),
    ("rule4-changpei", "长佩 2024/05/12 正文剧情", "正文剧情"),
    # 规则 9 其余统计键分支
    ("rule9-review", "总书评数：12 正文剧情", "正文剧情"),
    ("rule9-point", "文章积分：88 正文剧情", "正文剧情"),
    # 规则 10 其余简介标签分支
    ("rule10-blurb", "本文文案：正文剧情", "正文剧情"),
    ("rule10-note", "备注：正文剧情", "正文剧情"),
    # 规则 14 其余题材词分支
    ("rule14-ent", "【娱乐圈】正文剧情", "正文剧情"),
    # 规则 12 入V / 预收分支
    ("rule12-prev", "【预收】正文剧情", "正文剧情"),
]

# 额外边界输入：不手写预期值，仅在 NCM1 快照存在时逐字比对两边剥离结果一致。
# 含规则 4 年/月日期部分未被完整吃净等 NCM1 既有偏斜行为，原样对齐，不在规则表里固化奇怪输出。
_PREFIX_EXTRA_EQUIV_CORPUS = [
    "起点 2024年5月 正文剧情",
    "全文字数：30万 正文剧情",
    "內容簡介：正文剧情",
    "【入V】正文剧情",
    "【收藏】正文剧情",
    "，、；正文剧情",
    "",
    "   ",
    None,
]

# 反向样例：不符合规则完整匹配条件，前缀不得被剥。
_PREFIX_NEGATIVE_CASES = [
    "正文[标签]之后",
    "《书名》是一本好书",
    "作者在故事里出现",
    "晋江文学城写的故事",
    "收藏故事",
    "2024-05 的故事",
    "普通VIP内容",
    "故事开头。【完结】中间剧情",
    "《长风渡》是一部小说",
    "张三",
    "沈青梧穿成了配角，决定先好好活下去，不再纠结。",
]


def test_prefix_pattern_count_is_fifteen():
    """原实现仅 15 条；历史文档误写的 17 条不沿用。"""
    assert len(ad_diagnosis._PREFIX_PATTERNS) == 15


@pytest.mark.parametrize("label,text,expected", _PREFIX_POSITIVE_CASES)
def test_prefix_strip_positive_by_rule(label, text, expected):
    assert ad_diagnosis.strip_meta_prefix(text) == expected


@pytest.mark.parametrize("text", _PREFIX_NEGATIVE_CASES)
def test_prefix_strip_negative_samples_not_stripped(text):
    assert ad_diagnosis.strip_meta_prefix(text) == text


def test_prefix_strip_repeated_prefix():
    """连续重复前缀逐轮剥掉（rounds=30 内反复剥离）。"""
    assert ad_diagnosis.strip_meta_prefix("【完结】【完结】正文剧情") == "正文剧情"


def test_prefix_strip_can_leave_empty():
    """整段都是前缀时剥离后为空。"""
    assert ad_diagnosis.strip_meta_prefix("【完结】") == ""


def test_prefix_strip_untouched_plain_text():
    """无前缀的纯文本原样返回。"""
    plain = "沈青梧穿成了配角，决定先好好活下去，不再纠结。"
    assert ad_diagnosis.strip_meta_prefix(plain) == plain


def test_diagnose_summary_prefix_only_no_ad():
    """仅前缀、无广告词：前缀被剥，正文保留，changed=True，不判广告。"""
    result = ad_diagnosis.diagnose_summary("【完结】沈青梧穿成了配角，决定先好好活下去，不再纠结。")
    assert result["suspected_ad"] is False
    assert result["changed"] is True
    assert "沈青梧" in result["cleaned_suggestion"]


def test_diagnose_summary_prefix_plus_ad():
    """前缀 + 广告句：前缀剥离与广告诊断叠加，changed=True。"""
    result = ad_diagnosis.diagnose_summary("【完结】欢迎加入资源群：123456789，后续精彩剧情敬请期待。")
    assert result["suspected_ad"] is True
    assert result["changed"] is True


def test_diagnose_summary_prefix_in_middle_not_stripped():
    """前缀标记位于简介中间而非开头，不得被剥；纯剧情短路口径 changed=False。"""
    result = ad_diagnosis.diagnose_summary("故事开头。【完结】中间剧情")
    assert result["suspected_ad"] is False
    assert result["changed"] is False
    assert "【完结】" in result["cleaned_suggestion"]


def test_diagnose_summary_empty_and_short_with_prefix():
    """空简介早退；前缀 + 不足 6 字内容走不足长边界。"""
    assert ad_diagnosis.diagnose_summary("")["changed"] is False
    short = ad_diagnosis.diagnose_summary("【完结】推广")
    assert short["insufficient_length"] is True
    assert short["changed"] is True


def test_diagnose_summary_protects_title_author_plot():
    """正常书名 / 作者 / 剧情 / 符号不得被误剥。"""
    title = ad_diagnosis.diagnose_summary("《长风渡》是一部情节紧凑的小说，人物刻画细腻。")
    assert title["changed"] is False
    assert "《长风渡》" in title["cleaned_suggestion"]

    plot = ad_diagnosis.diagnose_summary("沈青梧穿成了配角，决定先好好活下去，不再纠结过去。")
    assert plot["changed"] is False
    assert "沈青梧" in plot["cleaned_suggestion"]


def test_diagnose_summary_prefix_concurrent_isolation():
    """并发诊断携带各自简介，前缀剥离互不污染。"""
    prefix_body = "【完结】沈青梧穿成了配角，决定先好好活下去，不再纠结。"
    plain_body = "故事从一个普通清晨开始，主角踏上前往远方的旅途。"

    def run(body):
        return ad_diagnosis.diagnose_summary(body)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run, [prefix_body, plain_body, plain_body, prefix_body]))

    assert results[0]["changed"] is True and "沈青梧" in results[0]["cleaned_suggestion"]
    assert results[1]["changed"] is False
    assert results[2]["changed"] is False
    assert results[3]["changed"] is True and "沈青梧" in results[3]["cleaned_suggestion"]


def test_prefix_matches_ncm1_snapshot_when_present():
    """本地存在 NCM1 固定 SHA 快照时，逐条比对正则文本 / flags / 剥离输出；无快照则跳过。"""
    import pathlib

    snapshot = (
        pathlib.Path(__file__).resolve().parents[3]
        / "_tmp-ncm1-source-audit" / "source" / "novelcloud" / "modules" / "adclean.py"
    )
    if not snapshot.exists():
        pytest.skip("NCM1 固定 SHA 快照未随包分发")

    import re as _re

    src = snapshot.read_text(encoding="utf-8").splitlines()
    frag = "\n".join(src[69:111])  # L70–111：_PREFIX_PATTERNS + strip_meta_prefix
    ns = {"re": _re}
    exec(compile(frag, "ncm1_adclean_prefix", "exec"), ns)

    ncm1_pats = ns["_PREFIX_PATTERNS"]
    ncm1_strip = ns["strip_meta_prefix"]
    assert len(ncm1_pats) == len(ad_diagnosis._PREFIX_PATTERNS) == 15
    for a, b in zip(ncm1_pats, ad_diagnosis._PREFIX_PATTERNS):
        assert a.pattern == b.pattern
        assert a.flags == b.flags

    for _, text, expected in _PREFIX_POSITIVE_CASES:
        assert ncm1_strip(text) == expected
        assert ad_diagnosis.strip_meta_prefix(text) == ncm1_strip(text)
    for text in _PREFIX_NEGATIVE_CASES:
        assert ad_diagnosis.strip_meta_prefix(text) == ncm1_strip(text) == text
    for text in _PREFIX_EXTRA_EQUIV_CORPUS:
        assert ad_diagnosis.strip_meta_prefix(text) == ncm1_strip(text)


def test_prefix_extra_equiv_corpus_none_safe():
    """额外边界输入在本地也是 None 安全、空值不报错；等价比对在快照测试完成。"""
    assert ad_diagnosis.strip_meta_prefix(None) == ""
    assert ad_diagnosis.strip_meta_prefix("   ") == ""
    plain = "故事从一个普通清晨开始，主角踏上前往远方的旅途。"
    assert ad_diagnosis.strip_meta_prefix(plain) == plain
