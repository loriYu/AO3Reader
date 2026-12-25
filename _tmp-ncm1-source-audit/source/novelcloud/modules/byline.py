"""文内署名提取。

作者补全优先级：文件名 → 文内署名（前言/章节首尾/番外标题附近）→ 联网检索。
本模块只负责从文内文本里抓候选署名，不做联网检索；抓不到返回空串，不猜测。
"""
from __future__ import annotations

import re

# `作者：xxx` / `作者: xxx` / `著：xxx`
_AUTHOR_COLON = re.compile(r"作\s*者\s*[：:∶﹕꞉︰;；]\s*([^\r\n【\[（(《]{1,25})")
# 行尾 `xxx 著` / `xxx著`
_AUTHOR_ZHU = re.compile(r"^\s*([^\s\d０-９，。、：:；;！？!？《》〈〉（）()\[\]【】]{1,12})\s*著\s*$")
# 中文后接 `by xxx`（by 前允许空白，不能是英文字母避免英文书名误拆）
_BY_INLINE = re.compile(r"(?<![A-Za-z])\s*[bB][yY]\s*[：:]?\s*([^\s_，,。()（）【】\[\]『』《》〈〉]{2,25})")

# 明显不是人名的词（章节名/简介小标题/广告位）
_BAD_NAME = re.compile(
    r"简介|内容简介|文案|正文|标签|字数|分类|更新|作者|书名|作品名|完结|连载|番外|推荐|整理|校对|www|http|\.com"
)


def _clean(name: str) -> str:
    name = (name or "").strip().strip(" -_—–－·.,，。")
    return name[:24]


def extract_author_byline(text: str) -> str:
    """从正文文本里抓文内署名；抓不到返回空串。

    扫描顺序：开头「作者：」行 → 行尾「xxx 著」→ 中文后 `by xxx`。
    只取第一个有效候选，避免把引文/章标题误当作者。
    """
    if not text:
        return ""

    m = _AUTHOR_COLON.search(text[:800])
    if m:
        name = _clean(m.group(1))
        if name and not _BAD_NAME.search(name):
            return name

    for line in text.splitlines()[:80]:
        m = _AUTHOR_ZHU.match(line.strip())
        if m:
            name = _clean(m.group(1))
            if name and not _BAD_NAME.search(name):
                return name

    m = _BY_INLINE.search(text[:800])
    if m:
        name = _clean(m.group(1))
        if name and not _BAD_NAME.search(name):
            return name

    return ""
