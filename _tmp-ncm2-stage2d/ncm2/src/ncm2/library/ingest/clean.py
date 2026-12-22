"""正文 / 简介清洗骨架。

本轮范围（保守、可回退）：
- 统一换行、去除行尾空白、规整连续空行、剥离首尾空行；
- 简介压缩空白并截断到列宽。

明确局限（不冒充完整精洗）：
- 广告 / 引流 / 水印 / 联系方式 / 疑似软广的规则定位与夹心广告片段级删除，
  以及乱码回收后的正文规整，归后续清洗批次；本模块不做整段自动删除。
- ``body_cleaned`` 标记仅表示已过排版规整骨架，不等同于人工复核完成的精洗。
"""

from __future__ import annotations

import re

_MULTI_BLANK = re.compile(r"\n{3,}")
_SUMMARY_MAX = 2000


def clean_body(text: str) -> str:
    """规整正文排版：换行归一、行尾去空白、连续空行压缩、首尾去空行。"""
    if not text:
        return ""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln.rstrip() for ln in normalized.split("\n")]
    body = "\n".join(lines)
    body = _MULTI_BLANK.sub("\n\n", body)
    return body.strip("\n")


def clean_summary(text: str) -> str:
    """压缩简介空白并截断到简介列宽。"""
    if not text:
        return ""
    collapsed = re.sub(r"\s+", " ", text).strip()
    return collapsed[:_SUMMARY_MAX]
