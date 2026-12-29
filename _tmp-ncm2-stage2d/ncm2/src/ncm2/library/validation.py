"""可编辑元数据字段的校验与归一化规则（批次 B2）。

规则来源（旧版 v0.4.207 真实源码核对，不臆造字段）：

- ``title``：``update_book_info`` 要求书名非空，截断 ``255``（``books.title`` 列宽）；
- ``author``：``clean_author`` 去首尾空白 / 连字符 / 分隔标点，可空，``255`` 列宽；
- ``completion``：取值固定为 ``已完结 / 未完结 / 未知``（``constants.Completion``）；
- ``tags``：JSON ``[{"g":分组,"t":标签}]`` 结构，见 ``tags.py``；
- ``summary``：``update_book_info`` strip 后截断 ``2000``；
- ``rating``：人工改星只允许 ``0=未评 / 2=普通 / 3=重点``；``1=待删候选`` 是程序
  定级判定标记，人工不改（``library.set_rating`` 口径）。

本模块只做纯函数校验 / 归一化，不访问数据库、不依赖 Qt。
"""

from __future__ import annotations

import re
from typing import Any

from .models import (
    COMPLETION_VALUES,
    RATING_CANDIDATE,
    RATING_FOCUS,
    RATING_NORMAL,
    RATING_UNRATED,
)

# 本批开放给受控写回的字段白名单。
# source_platform 仅开放给识别 / 导入链路的受控回填（候选必须来自 detect_source
# 标准名或空串）；人工编辑对话框仍不提供平台入口，series 继续关闭。
# update_seq / update_source 属连载专题；confirmed / needs_confirm / title_flagged /
# author_pending / body_cleaned 属确认 / 清洗专题；book_id / created_at 为身份与
# 时间戳，禁改。
EDITABLE_FIELDS: frozenset[str] = frozenset(
    {"title", "author", "completion", "tags", "summary", "rating", "source_platform"}
)

# 人工可设置的分级（排除程序判定的待删候选档 1）。
MANUAL_RATING_VALUES: tuple[int, ...] = (RATING_UNRATED, RATING_NORMAL, RATING_FOCUS)

TITLE_MAX = 255
AUTHOR_MAX = 255
SUMMARY_MAX = 2000
TAG_TEXT_MAX = 20

# 作者名首尾需要剥除的分隔符（对齐 identify.clean_author）。
_AUTHOR_TRIM = re.compile(r"[\s_\-—–－·.,，。、]+")
# 作者名里不允许出现的换行 / 制表符。
_AUTHOR_INLINE = re.compile(r"[\r\n\t]")


def clean_author(value: str | None) -> str:
    """归一化作者名：去首尾分隔标点 / 空白，压掉内部换行制表符。"""
    text = _AUTHOR_INLINE.sub(" ", str(value or "")).strip()
    text = _AUTHOR_TRIM.sub("", text)
    text = _AUTHOR_TRIM.sub("", text)
    return text.strip()[:AUTHOR_MAX]


def _validate_title(raw: Any) -> tuple[str, list[str]]:
    text = str(raw or "").strip()
    if not text:
        return "", ["书名不能为空"]
    if len(text) > TITLE_MAX:
        return text[:TITLE_MAX], [f"书名超长，已截断至 {TITLE_MAX} 字"]
    return text, []


def _validate_author(raw: Any) -> tuple[str, list[str]]:
    return clean_author(raw), []


def _validate_completion(raw: Any) -> tuple[str, list[str]]:
    text = str(raw or "").strip()
    if text not in COMPLETION_VALUES:
        return "", [f"完结状态取值非法：{text!r}（应为 { ' / '.join(COMPLETION_VALUES) }）"]
    return text, []


def _validate_summary(raw: Any) -> tuple[str, list[str]]:
    text = str(raw or "").strip()
    if len(text) > SUMMARY_MAX:
        return text[:SUMMARY_MAX], [f"简介超长，已截断至 {SUMMARY_MAX} 字"]
    return text, []


def _validate_rating(raw: Any) -> tuple[int, list[str]]:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 0, [f"分级取值非法：{raw!r}"]
    if value not in MANUAL_RATING_VALUES:
        return 0, [
            f"分级 {value} 不可由人工设置（仅允许 0 / 2 / 3；"
            "1=待删候选由程序判定）"
        ]
    return value, []


def _validate_source_platform(raw: Any) -> tuple[str, list[str]]:
    """平台回填只接受 16 个 detect_source 标准名或空串；自由文本一律拒绝。

    平台线索不得作为打星 / 清洗 / 删除 / 上传等危险操作的授权依据；本校验只是
    受控回填入口的最后一道收口，不据题材、作者名或文风推断平台。
    """
    text = str(raw or "").strip()
    if not text:
        return "", []
    from .ingest import source_platform as _platform

    if text in _platform.PLATFORM_ALIASES:
        return text, []
    return "", [f"来源平台取值非法：{text!r}（仅接受已知标准平台名或空串）"]


# 字段名 -> 校验函数。
_VALIDATORS = {
    "title": _validate_title,
    "author": _validate_author,
    "completion": _validate_completion,
    "summary": _validate_summary,
    "rating": _validate_rating,
    "source_platform": _validate_source_platform,
}


def validate_field(field: str, raw: Any) -> tuple[Any, list[str]]:
    """校验单个可编辑字段。

    返回 ``(归一化后的值, 警告/错误消息列表)``。错误消息非空表示该字段不合法，
    调用方不得写入。``tags`` 走 ``tags.py`` 单独校验。
    """
    if field not in EDITABLE_FIELDS:
        return None, [f"字段 {field!r} 不在本批可编辑白名单内"]
    if field == "tags":
        # 标签归一化 / 结构校验交给 tags 模块；这里只占位说明。
        return raw, []
    validator = _VALIDATORS[field]
    return validator(raw)


def filter_editable(changes: dict[str, Any]) -> dict[str, Any]:
    """从变更草稿中剔除非白名单字段，避免越权写入身份 / 标记字段。"""
    return {k: v for k, v in changes.items() if k in EDITABLE_FIELDS}
