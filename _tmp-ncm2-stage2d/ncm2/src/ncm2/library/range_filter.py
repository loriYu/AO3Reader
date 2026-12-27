"""列表列区间筛选文本解析（对齐 NCM1 v0.4.207 资料列表列区间口径）。

NCM1 列表页对「字符数 / 文件大小 / 条目数 / 版本」四类数值列提供单维区间筛选，
输入写法：

* 单值：``1000``（等价于上下界都是 1000）
* 闭区间：``1000-5000``
* 下界：``>=100``、``>100``
* 上界：``<=500``、``<500``

仅文件大小维度（``size_unit=True``）接受字节单位后缀 ``B / KB / MB / GB``
（``K / M / G`` 同义），按 1024 进制换算；计数维度（字数 / 章节 / 版本）不接受单位。

解析失败（空串以外的不可识别写法、计数维度误带单位、闭区间任一端解析失败、
下界大于上界且无法交换等）返回 ``(None, None)``；调用方不得套用任何区间条件，
不伪造结果。本模块为纯函数，不接触数据库、文件或云端。

闭区间（``左-右``）两端必须都成功解析；任一端不可识别（如 ``10-abc``、
``abc-10``、``10-``、``-10``、``10-20-30``）整体判为无效，不把任意一端
作为单边边界传入。
"""

from __future__ import annotations

import re
from typing import Optional

# 与 NCM1 _parse_range_filter 的单位换算因子保持一致（1024 进制）。
_UNIT_FACTORS = {
    "b": 1,
    "kb": 1024,
    "k": 1024,
    "mb": 1024 ** 2,
    "m": 1024 ** 2,
    "gb": 1024 ** 3,
    "g": 1024 ** 3,
}

_NUMBER_RE = re.compile(r"^([0-9]+(?:\.[0-9]+)?)\s*(b|kb|mb|gb|k|m|g)?$")


def _number(token: str, size_unit: bool) -> Optional[int]:
    """解析单个数值（可带单位）；不可识别返回 ``None``。"""
    token = token.strip().replace(",", "").lower()
    match = _NUMBER_RE.match(token)
    if not match:
        return None
    value = float(match.group(1))
    suffix = match.group(2)
    if suffix:
        if not size_unit:
            return None
        value *= _UNIT_FACTORS[suffix]
    return int(value)


def parse_range(
    text: str, *, size_unit: bool = False
) -> tuple[Optional[int], Optional[int]]:
    """把一段区间文本解析为 ``(下界, 上界)``；任一缺省为 ``None``。

    解析整体失败时返回 ``(None, None)``，调用方按「不限制」处理。
    """
    token = (text or "").strip()
    if not token:
        return None, None

    low: Optional[int] = None
    high: Optional[int] = None

    if token.startswith(">="):
        low = _number(token[2:], size_unit)
    elif token.startswith("<="):
        high = _number(token[2:], size_unit)
    elif token.startswith(">"):
        low = _number(token[1:], size_unit)
        if low is not None and not size_unit:
            low += 1
    elif token.startswith("<"):
        high = _number(token[1:], size_unit)
        if high is not None and not size_unit:
            high -= 1
    elif "-" in token:
        left, right = token.split("-", 1)
        low = _number(left, size_unit)
        high = _number(right, size_unit)
        # 闭区间两端必须都成功解析；任一端失败则整体无效，不出单边边界。
        if low is None or high is None:
            return None, None
    else:
        low = high = _number(token, size_unit)

    if low is None and high is None:
        return None, None
    if low is not None and high is not None and low > high:
        low, high = high, low
    return low, high
