"""标签结构解析、归一化与序列化（批次 B2）。

旧版 ``books.tags`` 列存 JSON 文本：``[{"g": 分组, "t": 标签}]``
（``novelcloud/db/models.py`` Book.tags 注释、``modules/tagging.py``）。

本批口径：
- 保留该 JSON 结构，不改成逗号字符串，避免破坏旧版兼容；
- 解析容错：旧数据可能是 ``[{"t": ...}]`` 或缺 ``g``，也可能是纯字符串列表；
- 完整分类词库归组（性向 / 题材 / 世界观背景…）属标签识别专题，本批人工新增标签
  分组记为 ``其他``，不移植整套 taxonomy；
- 标签去重按标签名 ``t``；空白与长度限制对齐旧版 ``normalize_manual`` 的 20 字上限。
"""

from __future__ import annotations

import json
import re
from typing import Any

from .validation import TAG_TEXT_MAX

# 人工标签分隔符（对齐 tagging.SPLIT：空白、顿号、逗号、分号、斜杠、竖线、加号等）。
_SPLIT = re.compile(r"[\s、，,；;/|｜+·]+")
# 标签文本首尾需要剥除的标点。
_TRIM = re.compile(r"^[\s（(【\[「『】\]）」』·.,，。]+|[\s（(【\[「『】\]）」』·.,，。]+$")

DEFAULT_GROUP = "其他"


def parse_tags(raw: Any) -> list[dict[str, str]]:
    """解析旧版标签 JSON 文本 / 列表；非法或空返回空列表。

    容错：元素可为 ``dict``（取 ``g`` / ``t``）或纯字符串。
    """
    if raw is None:
        return []
    data: Any = raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return []
    if not isinstance(data, list):
        return []

    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in data:
        if isinstance(item, dict):
            tag = str(item.get("t") or "").strip()
            group = str(item.get("g") or DEFAULT_GROUP)
        elif isinstance(item, str):
            tag = item.strip()
            group = DEFAULT_GROUP
        else:
            continue
        tag = _TRIM.sub("", tag)
        if not tag or tag in seen:
            continue
        seen.add(tag)
        out.append({"g": group or DEFAULT_GROUP, "t": tag[:TAG_TEXT_MAX]})
    return out


def normalize_tags_text(text: str) -> list[dict[str, str]]:
    """把人工自由文本（顿号 / 空格 / 逗号分隔）归一化为标签结构。

    不认识的标签名归到 ``其他`` 分组；完整词库归组归标签识别专题。
    """
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for part in _SPLIT.split(str(text or "")):
        tag = _TRIM.sub("", part.strip())
        if not tag or tag in seen:
            continue
        seen.add(tag)
        out.append({"g": DEFAULT_GROUP, "t": tag[:TAG_TEXT_MAX]})
    return out


def serialize_tags(tags: list[dict[str, str]]) -> str:
    """序列化为旧版兼容 JSON 文本；空列表返回空串（对齐 ``as_json``）。"""
    if not tags:
        return ""
    return json.dumps(tags, ensure_ascii=False)


def tags_to_text(tags: list[dict[str, str]]) -> str:
    """标签结构回填到编辑框：顿号连接标签名（不含分组）。"""
    return "、".join(item["t"] for item in tags if item.get("t"))


def tags_equal(left: list[dict[str, str]], right: list[dict[str, str]]) -> bool:
    """按标签名集合比较（顺序与分组差异不视为变更）。"""
    return {i["t"] for i in left} == {i["t"] for i in right}


def merge_groups(
    old_tags: list[dict[str, str]], new_text: str
) -> list[dict[str, str]]:
    """以新标签为准，保留原有同名标签的分组。

    编辑框只回填标签名、不含分组；写回时同名标签沿用旧分组，新增标签才按
    ``tag_taxonomy.normalize_manual`` 归到体系分组（不认识的归 ``其他``），避免
    整组被无提示降级到「其他」。旧标签中未出现在新集合的条目被移除（与整体
    替换语义一致）。

    ``new_text`` 兼容两种形态：标签 JSON 文本 / 列表（结构化候选），或编辑框
    自由文本（顿号 / 空格 / 逗号分隔）；结构化输入按标签结构解析，自由文本
    才走 ``normalize_manual`` 规整，不退回逐字符拆分 JSON。
    """
    old_groups = {
        item["t"]: (item.get("g") or DEFAULT_GROUP) for item in old_tags
    }
    parsed = parse_tags(new_text)
    if parsed:
        new_list = parsed
    else:
        # 自由文本分支接入标签体系规整：认识的标签归体系分组，不认识归其他；
        # 仍保留原分隔兼容，不做逐字符拆分。
        from .ingest import tag_taxonomy

        new_list = tag_taxonomy.normalize_manual(str(new_text or ""))
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for tag in new_list:
        name = tag["t"]
        if name in seen:
            continue
        seen.add(name)
        new_group = tag.get("g") or DEFAULT_GROUP
        out.append({"g": old_groups.get(name, new_group), "t": name})
    return out
