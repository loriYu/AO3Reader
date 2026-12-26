"""内建规则与词典常量（迁入自 NCM1 固定版本 eaa36658）。

口径：
- 规则数量、ID、名称、目标、表达式、替换值、优先级、启用语义逐项对齐 NCM1
  ``modules/rules.py`` 的 ``DEFAULT_RULES`` / ``DEFAULT_LEXICON``，不自行简化、
  合并、改写或遗漏；
- 本批规则为代码内建只读常量：不新增数据库表、不新增 ``rules.json``、不实现
  规则持久化编辑；
- 规则集版本 / 摘要留痕口径对齐既有 ``library/clean_service.py``：规则清单变化
  必须递增版本；摘要由规则完整内容（字段 + 词典）按确定顺序实际计算，可重复复现。
"""

from __future__ import annotations

import json

from ..core.hash_service import HashService

#: 规则集版本（内建规则清单变化时必须递增；旧预览不得沿用旧版本结果）。
RULE_SET_VERSION = "rules-p1-b-1"

#: 内建正则规则（逐字段对齐 NCM1 ``DEFAULT_RULES``）。
#: 字段：id / name / target / pattern / replacement / enabled / priority。
#: 展示顺序为下表原始声明顺序；执行顺序由 ``engine.enabled_rules`` 按
#: ``(priority, id)`` 稳定排序。
DEFAULT_RULES: tuple[dict[str, object], ...] = (
    {
        "id": "r_site_suffix",
        "name": "去掉网址后缀",
        "target": "filename",
        "pattern": r"(?:www\.)?[A-Za-z0-9\-]+\.(?:com|net|org|cn|cc|xyz|top|info|me|la)",
        "replacement": "",
        "enabled": True,
        "priority": 10,
    },
    {
        "id": "r_site_bracket",
        "name": "去掉【某某小说网】类站点标签",
        "target": "filename",
        "pattern": r"【[^】]{0,12}(?:网|书屋|书城|论坛|社区|首发|下载)】",
        "replacement": "",
        "enabled": True,
        "priority": 20,
    },
    {
        "id": "r_pipe_category_prefix",
        "name": "去掉丨分类丨 / |分类| 前缀",
        "target": "filename",
        # 网盘/论坛导出的书名常带一段分类前缀：`丨近代现代丨《默脉》作者∶木更木更`
        # `|BL同人 | 《大宋第一衙内》作者：素衣渡江`
        # 竖线有三种常见写法：`丨`（U+4E38，中文竖笔）、`|`（半角）、`｜`（全角）。
        # 只剥开头这一段分类，不动后面的书名和「作者：」，作者仍交给识别器解析。
        "pattern": r"^\s*[丨|｜]\s*[^丨|｜]{1,40}?\s*[丨|｜]\s*",
        "replacement": "",
        "enabled": True,
        "priority": 15,
    },
    {
        "id": "r_favorites_prefix",
        "name": "去掉「1.1万收藏」/「1.1万收藏 +」前缀",
        "target": "filename",
        # 网盘包名/文件名常见的收藏数前缀：`1.1万收藏背刺主角后`、
        # `1.2万收藏 + 在全球选秀当顶流`、`3000收藏 书名`。
        # 只剥开头这一段，后面的书名原样保留。
        "pattern": r"^\s*\d+(?:\.\d+)?\s*(?:万|千|百)?\s*收藏\s*(?:\+|＋)?\s*[-—–·:：、]?\s*",
        "replacement": "",
        "enabled": True,
        "priority": 12,
    },
    {
        "id": "r_genre_bracket_head",
        "name": "去掉书名开头的题材标签（【快穿】/〔快穿〕等）",
        "target": "filename",
        # 只剥「整个方括号就是题材词」的情况，不当成通用去括号：
        # `【快穿】攻略对象都是深井冰` 要清洗；`【综英美】蝙蝠搭档` 这类同人前缀不硬删。
        "pattern": (
            r"^\s*[【\[［〖〔]\s*(?:快穿|穿书|娱乐圈|向哨|哨向|无限流|重生|穿越|系统|末世|星际|"
            r"ABO|全息|机甲|修仙|仙侠|玄幻|武侠|校园|电竞|直播|种田文?|豪门|宫廷|宫斗|"
            r"悬疑|刑侦|甜宠|爽文|虐文|万人迷|无CP|双性|生子|女尊|兽人|异能|位面|网游|"
            r"竞技|职场|短篇|团宠)\s*[】\]］〗〕]\s*"
        ),
        "replacement": "",
        "enabled": True,
        "priority": 11,
    },
    {
        "id": "r_genre_bracket_tail",
        "name": "去掉书名结尾的题材标签（【快穿】/〔快穿〕等）",
        "target": "filename",
        # 对应结尾写法：`和主神结仇后【快穿】`、`恋爱游戏【娱乐圈】`。
        "pattern": (
            r"\s*[【\[［〖〔]\s*(?:快穿|穿书|娱乐圈|向哨|哨向|无限流|重生|穿越|系统|末世|星际|"
            r"ABO|全息|机甲|修仙|仙侠|玄幻|武侠|校园|电竞|直播|种田文?|豪门|宫廷|宫斗|"
            r"悬疑|刑侦|甜宠|爽文|虐文|万人迷|无CP|双性|生子|女尊|兽人|异能|位面|网游|"
            r"竞技|职场|短篇|团宠)\s*[】\]］〗〕]\s*$"
        ),
        "replacement": "",
        "enabled": True,
        "priority": 11,
    },
    {
        "id": "r_chapter_space",
        "name": "章节号规范（全角数字→半角）",
        "target": "chapter",
        "pattern": r"^(第)\s*([０-９]{1,6})\s*([章节回])",
        "replacement": r"\1\2\3",
        "enabled": True,
        "priority": 30,
    },
)

#: 三类固定词典（逐字对齐 NCM1 ``DEFAULT_LEXICON``）。
DEFAULT_LEXICON: dict[str, tuple[str, ...]] = {
    "version": (
        "精校版", "精校", "修订版", "校对版", "典藏版", "珍藏版", "完整版", "全集", "合集",
        "未删减", "完整精校", "精排", "精排版", "番外全", "V2", "V3", "V4",
    ),
    "status": ("完结", "已完结", "全本", "完本", "连载中", "连载", "未完结", "太监", "TJ"),
    "quality": ("无广告", "去水印", "无弹窗", "纯净版", "无水印", "无乱码"),
}

#: 内建默认广告词表。
#: NCM1 ``RuleStore.ad_keywords`` 默认即为空列表；广告词 / 自定义正则来自用户
#: 手工补充或规则生成确认，属后续规则持久化批次。本批不迁入任何用户词表，
#: 也不臆造默认广告词。
DEFAULT_AD_KEYWORDS: tuple[str, ...] = ()


def rule_ids() -> list[str]:
    """规则名（ID）清单，按 ``DEFAULT_RULES`` 原始声明顺序。"""
    return [str(rule["id"]) for rule in DEFAULT_RULES]


#: 参与摘要的规则字段（固定键序，缺省值取 ``rule.get``）。
_RULE_FIELDS: tuple[str, ...] = (
    "id",
    "name",
    "target",
    "pattern",
    "replacement",
    "enabled",
    "priority",
)


def _rules_payload(rules: object) -> list[dict[str, object]]:
    """按固定字段顺序构造规则内容载荷（确定性，不依赖 dict 内部哈希顺序）。"""
    return [{key: rule.get(key) for key in _RULE_FIELDS} for rule in rules]


def _lexicon_payload(lexicon: dict[str, tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
    """词典载荷：类别按传入词典声明顺序，条目保序。"""
    return {category: tuple(words) for category, words in lexicon.items()}


def _patterns_payload(patterns: object) -> list[dict[str, object]]:
    """额外正则载荷：条目保序，纳入表达式内容与编译 flags（整数）。

    已编译正则取其 ``pattern`` 与 ``flags``；裸字符串兜底取文本、flags=0。
    """
    out: list[dict[str, object]] = []
    for pattern in patterns or ():
        out.append(
            {
                "pattern": getattr(pattern, "pattern", str(pattern)),
                "flags": int(getattr(pattern, "flags", 0)),
            }
        )
    return out


def _store_rules_payload(store_rules: object) -> dict[str, dict[str, object]]:
    """按部位规整持久化词库规则载荷（确定性键序 / 次序）。

    入参为 ``{部位: {"keywords": [...], "patterns": [...]}}``；未参与某部位的规则
    不进入该部位分组，摘要因此能区分规则实际适用范围。空 / 缺省返回空 dict。
    """
    out: dict[str, dict[str, object]] = {}
    for target, group in (store_rules or {}).items():
        group = group or {}
        keywords = tuple(str(word) for word in (group.get("keywords") or ()))
        patterns = _patterns_payload(group.get("patterns") or ())
        if not keywords and not patterns:
            continue
        out[str(target)] = {"keywords": keywords, "patterns": patterns}
    return out


def compute_rule_digest(
    rules: object = DEFAULT_RULES,
    lexicon: dict[str, tuple[str, ...]] = DEFAULT_LEXICON,
    version: str = RULE_SET_VERSION,
    extra_keywords: object = (),
    extra_patterns: object = (),
    store_rules: object = None,
) -> str:
    """规则集完整内容摘要（可注入规则 / 词典 / 版本 / 本次诊断上下文，供留痕复用）。

    摘要纳入：规则集版本标识、每条规则的 id/name/target/pattern/replacement/
    enabled/priority、三类固定词典完整条目、本次显式传入的额外广告词 / 正则
    （正则含表达式内容与 flags），以及持久化词库按部位分组的规则（``store_rules``）。
    序列化采用确定性 ``json`` 编码（键序、列表顺序固定，``ensure_ascii=False``）；
    相同规则内容、相同顺序得到相同摘要，任一规则表达式、替换值、优先级、目标、
    启用状态、词典条目，或本次额外广告词 / 正则、词库分组规则的增删改、flags 变化，
    摘要必然变化。

    ``store_rules`` 按部位分组记录本次评估到的词库规则；被范围排除的规则不进入
    对应部位分组。无词库注入时该字段为空 dict，摘要与 P1-B 基线完全一致。

    额外词 / 正则仅参与单向哈希计算，明文不写入结果、日志或普通审计记录。
    """
    payload: dict[str, object] = {
        "rule_set_version": version,
        "rules": _rules_payload(rules),
        "lexicon": _lexicon_payload(lexicon),
        "extra_keywords": tuple(str(word) for word in (extra_keywords or ())),
        "extra_patterns": _patterns_payload(extra_patterns),
    }
    # 词库分组规则仅在非空时入摘要；无词库 / 规则全停用时不写该键，
    # 摘要与 P1-B 基线完全一致。
    store_payload = _store_rules_payload(store_rules)
    if store_payload:
        payload["store_rules"] = store_payload
    return HashService.hash_bytes(
        json.dumps(payload, ensure_ascii=False, sort_keys=False, separators=(",", ":")).encode("utf-8")
    )


def rule_digest() -> str:
    """规则集完整内容摘要（与被清洗内容无关），基于内建默认规则与词典，无额外上下文。"""
    return compute_rule_digest()
