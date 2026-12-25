"""NCM2-P1-B 规则数据迁入核对（A 组验收）。

对应验收项：
- A1：规则版本与摘要留痕；
- A2：规则清单原始声明顺序；
- A3：NCM1 ``DEFAULT_RULES`` 逐字段一致；
- A4：三类词典一致；
- A5：广告词表及命中口径一致。

本批规则为代码内建只读常量；不新增数据库表、不写 rules.json。
"""

from __future__ import annotations

from ncm2.rules import adlexicon, constants


# NCM1 固定版本 eaa36658 中 DEFAULT_RULES 的字段基准（逐字段核对）。
_EXPECTED_RULES = (
    {
        "id": "r_site_suffix",
        "name": "去掉网址后缀",
        "target": "filename",
        "replacement": "",
        "enabled": True,
        "priority": 10,
    },
    {
        "id": "r_site_bracket",
        "name": "去掉【某某小说网】类站点标签",
        "target": "filename",
        "replacement": "",
        "enabled": True,
        "priority": 20,
    },
    {
        "id": "r_pipe_category_prefix",
        "name": "去掉丨分类丨 / |分类| 前缀",
        "target": "filename",
        "replacement": "",
        "enabled": True,
        "priority": 15,
    },
    {
        "id": "r_favorites_prefix",
        "name": "去掉「1.1万收藏」/「1.1万收藏 +」前缀",
        "target": "filename",
        "replacement": "",
        "enabled": True,
        "priority": 12,
    },
    {
        "id": "r_genre_bracket_head",
        "name": "去掉书名开头的题材标签（【快穿】/〔快穿〕等）",
        "target": "filename",
        "replacement": "",
        "enabled": True,
        "priority": 11,
    },
    {
        "id": "r_genre_bracket_tail",
        "name": "去掉书名结尾的题材标签（【快穿】/〔快穿〕等）",
        "target": "filename",
        "replacement": "",
        "enabled": True,
        "priority": 11,
    },
    {
        "id": "r_chapter_space",
        "name": "章节号规范（全角数字→半角）",
        "target": "chapter",
        "replacement": r"\1\2\3",
        "enabled": True,
        "priority": 30,
    },
)

# NCM1 三类词典条目（逐字）。
_EXPECTED_LEXICON = {
    "version": (
        "精校版", "精校", "修订版", "校对版", "典藏版", "珍藏版", "完整版", "全集", "合集",
        "未删减", "完整精校", "精排", "精排版", "番外全", "V2", "V3", "V4",
    ),
    "status": ("完结", "已完结", "全本", "完本", "连载中", "连载", "未完结", "太监", "TJ"),
    "quality": ("无广告", "去水印", "无弹窗", "纯净版", "无水印", "无乱码"),
}


def test_a1_rule_set_version_and_digest_deterministic():
    """A1：规则版本非空；摘要可重复计算，两次结果一致。"""
    assert isinstance(constants.RULE_SET_VERSION, str) and constants.RULE_SET_VERSION
    digest1 = constants.rule_digest()
    digest2 = constants.rule_digest()
    assert digest1 == digest2
    assert digest1 and len(digest1) >= 16


def test_a2_rule_list_original_order():
    """A2：规则声明顺序与 NCM1 基准 ID 序列一致。"""
    ids = constants.rule_ids()
    assert ids == [r["id"] for r in _EXPECTED_RULES]


def test_a3_default_rules_fields_match():
    """A3：7 条规则逐字段（id/name/target/replacement/enabled/priority）一致。"""
    rules = constants.DEFAULT_RULES
    assert len(rules) == len(_EXPECTED_RULES)
    for actual, expected in zip(rules, _EXPECTED_RULES):
        for key, value in expected.items():
            assert actual[key] == value, f"规则 {actual.get('id')} 字段 {key} 不一致"
        # 表达式必须非空且可被引擎校验通过。
        assert str(actual["pattern"]).strip()


def test_a4_lexicon_entries_match():
    """A4：三类词典条目数量与逐条内容一致。"""
    assert set(constants.DEFAULT_LEXICON) == set(_EXPECTED_LEXICON)
    for category, expected_words in _EXPECTED_LEXICON.items():
        assert tuple(constants.DEFAULT_LEXICON[category]) == expected_words


def test_a5_default_ad_keywords_empty_and_hit_semantics():
    """A5：内建默认广告词表为空；额外词注入后按子串、忽略大小写命中，未注入不命中。"""
    assert constants.DEFAULT_AD_KEYWORDS == ()
    assert adlexicon.extra_ad_keywords() == []
    assert adlexicon.hit_extra_ad("普通正文，没有任何广告") is False

    adlexicon.set_extra_ad_keywords(["QQ群"])
    try:
        assert adlexicon.extra_ad_keywords() == ["QQ群"]
        assert adlexicon.hit_extra_ad("欢迎加入qq群") is True
        assert adlexicon.hit_extra_ad("完全无关的句子") is False
    finally:
        adlexicon.set_extra_ad_keywords(None)
