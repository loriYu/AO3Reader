"""来源平台三级识别纯函数（迁入自 NCM1 ``modules/source_platform.py``）。

只读线索：返回 N1 标准平台名；认不出一律返回空字符串（台账记为「未知」），
不靠题材、作者名或正文风格硬猜。标准名表与标签题材体系相互独立。

三级匹配，按可靠性从高到低：
  1. 文件名里的站名标签（方括号段 / 整名）
  2. 压缩包名 / 上级目录名
  3. 正文首尾水印、网址、作者专栏名

本模块为独立纯函数，不改动既有 ``normalize.normalize_platform`` 的兼容行为；
不写库、不触网络、不接读取目录之外的任何文件。
"""

from __future__ import annotations

import re

# 标准名 -> 别名（小写匹配用）。别名只收明确指向某站的写法。
# 逐项对齐 NCM1 固定 SHA eaa36658 ``source_platform.PLATFORM_ALIASES``。
PLATFORM_ALIASES: dict[str, tuple[str, ...]] = {
    "废文": ("废文", "废文网", "废文楼", "废文小说", "废文论坛"),
    "海棠": ("海棠", "海棠线上", "海棠文学", "海棠文化"),
    "Popo": ("popo", "啵啵", "露珠", "popo原创", "po原创"),
    "长佩": ("长佩", "长佩文学", "长佩阅读"),
    "晋江": ("晋江", "晋江文学城", "晋江文学"),
    "起点": ("起点", "起点中文网", "创世中文网"),
    "番茄": ("番茄", "番茄小说", "番茄畅听"),
    "AO3": ("ao3", "archiveofourown", "archive of our own"),
    "Lofter": ("lofter", "乐乎", "老福特"),
    "刺猬猫": ("刺猬猫", "刺猬猫阅读"),
    "寒武纪年": ("寒武纪年", "寒武"),
    "书耽": ("书耽",),
    "白熊阅读": ("白熊阅读", "白熊"),
    "书旗": ("书旗", "书旗小说"),
    "17K": ("17k", "17k小说"),
    "飞卢": ("飞卢", "飞卢小说"),
}

# 站名在文本里出现的常见前缀/引流搭配，辅助命中（只在别名未覆盖时兜底）。
_BRACKET_RE = re.compile(r"[（(【\[［『]([^）)】\]］』]{1,40})[）)】\]］』]")


def _match_text(text: str) -> str:
    """在一段文本里找第一个命中的标准平台名。"""
    if not text:
        return ""
    low = text.lower()
    for standard, aliases in PLATFORM_ALIASES.items():
        for alias in aliases:
            if alias and alias.lower() in low:
                return standard
    return ""


def detect_source(
    filename: str = "",
    archive_name: str = "",
    head: str = "",
    tail: str = "",
) -> str:
    """按三级匹配返回标准平台名；都认不出返回 ``""``。

    匹配顺序：文件名标签 → 压缩包/目录名 → 正文首尾水印。
    命中即返回，不做跨平台合并。
    """
    # 1) 文件名方括号段 + 整名
    for seg in _BRACKET_RE.findall(filename or ""):
        hit = _match_text(seg)
        if hit:
            return hit
    hit = _match_text(filename or "")
    if hit:
        return hit

    # 2) 压缩包名 / 上级目录名
    hit = _match_text(archive_name or "")
    if hit:
        return hit

    # 3) 正文首尾水印、网址、专栏名
    for sample in (tail or "", head or ""):
        hit = _match_text(sample)
        if hit:
            return hit

    return ""
