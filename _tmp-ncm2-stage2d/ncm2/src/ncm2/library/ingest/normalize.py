"""元数据归一候选线索（IN-next-A A3，纯函数，不访问数据库 / Qt）。

口径（保守、可解释，不覆盖原始元数据）：
- 来源平台别名归一：别名 → 标准名；命中规则与来源留痕；**未命中保留原始值并标
  待确认**，不据题材、作者姓名或正文风格推断平台；
- 标题 / 作者归一：分隔符、常见后缀与空白规整，复用既有 ``validation.clean_author``；
  归一值仅作候选线索，原始 ``title / author / source_platform`` 不被覆盖；
- 旧版完整词库（``source_platform.py`` / ``naming.py`` / ``adlexicon.py`` 等）源码
  不在本仓库，本批仅落地可由现有规则与已知别名复核的最小映射；完整词库对齐归后续
  专题，不在此处臆造旧版规则。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..validation import clean_author

# 平台标准名 → 别名集合（小写、去空白后比对）。
# 仅收多字词与明确英文标识；易与作者名 / 正文混淆的单字母 / 缩写不纳入，避免误判。
_PLATFORM_ALIASES: dict[str, frozenset[str]] = {
    "废文": frozenset({"废文", "废文网", "废文联盟", "feiwen"}),
    "海棠": frozenset({"海棠", "海棠文", "海棠线", "haitang"}),
    "popo": frozenset({"popo", "popo文", "po18", "po18文", "popopopo"}),
    "长佩": frozenset({"长佩", "长佩文学", "长佩阅读", "longpei"}),
    "晋江": frozenset({"晋江", "晋江文学城", "jjwxc", "jj"}),
    "起点": frozenset({"起点", "起点中文", "起点中文网", "qidian"}),
    "番茄": frozenset({"番茄", "番茄小说", "番茄免费小说", "fanqie"}),
    "AO3": frozenset({"ao3", "archive of our own", "archiveofourown"}),
    "lofter": frozenset({"lofter", "lof", "乐乎", "网易乐乎"}),
}

# 反向索引：别名（小写）→ 标准名。
_ALIAS_TO_STANDARD: dict[str, str] = {
    alias: standard
    for standard, aliases in _PLATFORM_ALIASES.items()
    for alias in aliases
}
# 标准名自身也视为已知命中。
for _standard in _PLATFORM_ALIASES:
    _ALIAS_TO_STANDARD.setdefault(_standard.lower(), _standard)

# 标题装饰括号集合（查重匹配与展示归一共享，避免两套规则分叉）：
# 成对书名号《》〈〉、日式引号「」『』、方括号【】[]、全角/半角圆括号（）()。
# 仅去除包裹性装饰括号；不删除标题内部的其他标点或实质性字符，也不扩大为“所有标点全删”。
_TITLE_DECOR_BRACKETS = re.compile(r"[《》〈〉「」『』【】\[\]（）()]+")
_WS = re.compile(r"\s+")
_TITLE_SUFFIX = re.compile(r"[\s·\-—–_]+$")


@dataclass(frozen=True)
class PlatformNorm:
    """平台归一结果。"""

    standard: str          # 归一标准名；未命中时保留原始值
    known: bool           # 是否命中词库（标准名或别名）
    source: str           # canonical / alias / unknown
    hit_alias: str        # 命中的别名原文（未命中为空）


def normalize_platform(raw: str | None) -> PlatformNorm:
    """归一来源平台；未命中保留原值并标 unknown，不猜测。"""
    text = str(raw or "").strip()
    if not text:
        return PlatformNorm(standard="", known=False, source="", hit_alias="")
    key = _WS.sub("", text).lower()
    if key in _ALIAS_TO_STANDARD:
        standard = _ALIAS_TO_STANDARD[key]
        if key == standard.lower():
            return PlatformNorm(standard=standard, known=True, source="canonical", hit_alias=standard)
        return PlatformNorm(standard=standard, known=True, source="alias", hit_alias=text)
    # 未命中：保留原始值，待确认；不做题材 / 风格推断。
    return PlatformNorm(standard=text, known=False, source="unknown", hit_alias="")


def match_normalize_title(raw: str | None) -> str:
    """查重匹配用标题归一（与 dedupe 共享同一纯函数）。

    去除装饰括号、压掉全部空白、转小写；不删除标题内部其他标点或实质字符。
    匹配归一仅用于比对，原始标题保留在 ``books.title``，不被覆盖。
    """
    text = _TITLE_DECOR_BRACKETS.sub("", str(raw or ""))
    return _WS.sub("", text).lower()


def normalize_title(raw: str | None) -> str:
    """标题归一候选线索（展示 / 留痕用）：去装饰括号、压单空格、去尾分隔符；不改原始标题。"""
    text = _TITLE_DECOR_BRACKETS.sub("", str(raw or ""))
    text = _WS.sub(" ", text).strip()
    text = _TITLE_SUFFIX.sub("", text)
    return text[:255]


def normalize_author(raw: str | None) -> str:
    """作者归一候选线索：复用既有 clean_author 规整。"""
    return clean_author(raw)
