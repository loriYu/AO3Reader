"""内建规则与词典常量（迁入自 NCM1 固定版本 eaa36658）。

口径：
- 规则数量、ID、名称、目标、表达式、替换值、优先级、启用语义逐项对齐 NCM1
  ``modules/rules.py`` 的 ``DEFAULT_RULES`` / ``DEFAULT_LEXICON``，不自行简化、
  合并、改写或遗漏；
- 本批规则为代码内建只读常量：不新增数据库表、不新增 ``rules.json``、不实现
  规则持久化编辑；
- 规则集版本 / 摘要留痕口径对齐既有 ``library/clean_service.py``：规则清单变化
  必须递增版本，摘要由规则名清单按确定顺序实际计算，可重复复现。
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


def rule_digest() -> str:
    """规则清单摘要：规则名清单 SHA-256（与被清洗内容无关）。

    口径对齐 ``library/clean_service.rule_digest``：``json.dumps(..., sort_keys=True)``
    后取哈希；摘要可重复计算，规则清单变化时摘要随之变化。
    """
    return HashService.hash_bytes(
        json.dumps(rule_ids(), sort_keys=True).encode("utf-8")
    )
