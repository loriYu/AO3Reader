"""TXT 正文头部元数据识别规则（NCM1 固定快照 ``parsers/txt.py`` 迁移）。

语义基线：NCM1 固定 SHA ``eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`` 的
``modules/parsers/txt.py`` 第 135–164 行五组规则，以及第 261–268 行首匹配助手、
第 299–312 行作者核验与番外判定。

本模块只做识别与建议，是**纯函数层**：
- 不读数据库、不访问文件系统 / Qt / 网络；相同输入给出确定性结果；
- 正则 pattern、flags、顺序、分组、匹配边界与 NCM1 逐项对齐，不凭经验改写；
- 规则产出的标题 / 作者只作为兜底候选，调用方必须保护文件名 / sidecar 已有人工值。
"""

from __future__ import annotations

import re

#: 正文头部取前若干字符做标题 / 作者候选提取（对齐 NCM1 HEAD_CHARS）。
HEAD_CHARS = 20000
#: 正文尾部取后若干字符做番外线索（对齐 NCM1 TAIL_CHARS）。
TAIL_CHARS = 5000

# ---- 标题行规则（NCM1 TITLE_PATTERNS，顺序保持不变）----
TITLE_PATTERNS = [
    re.compile(r"^\s*(?:书名|作品名|小说名|书籍名称)\s*[：:]\s*([^\n]{1,60})$", re.MULTILINE),
    re.compile(r"^\s*《([^》\n]{1,60})》\s*$", re.MULTILINE),
]

# ---- 作者行规则（NCM1 AUTHOR_PATTERNS，顺序保持不变）----
AUTHOR_PATTERNS = [
    # 冒号后只允许空格/制表符/全角空格，不能用 \\s —— \\s 含换行，会把下一行抓进来。
    # 以前「作者：」后面空着、下一行是「简介：」，整本被记成作者「简介：」。
    re.compile(
        r"^\s*(?:作\s*者|作者|著\s*者)[ \t\u3000]*[：:∶﹕꞉][ \t\u3000]*(\S[^\n]{0,39}?)(?:\s*著)?$",
        re.MULTILINE,
    ),
    # 「某某著」只认「著」结尾，且作者名不含空白/数字/标点，避免把「第4章 与金漪合作」当作者
    re.compile(
        r"^[\s\u3000]*([^\s\d０-９，。、：:；;！？!?,.'\"《》〈〉（）()\[\]【】]{1,12})\s*著\s*$",
        re.MULTILINE,
    ),
]

# 章标题/卷号出现在「作者」里就丢弃，宁可没有元数据作者，也不要误报作者冲突
SUSPECT_AUTHOR_RE = re.compile(r"第[\d０-９零一二三四五六七八九十百千万两]{1,12}[章节回卷部集篇]")

# 「简介：」「文案」「正文」这类正文小标题被当成作者名的一律丢掉。
# 只认「整串就是小标题」或必不可能是人名的词；像「作者不是神」「蠢作者魚魚」
# 这种带字样的真笔名不能被误伤。
NOT_A_NAME_RE = re.compile(
    r"^(?:简介|内容简介|文案|正文|状态|标签|字数|分类|更新|作者|书名|作品名)[:：]?$"
    r"|简介|正文"
)

EXTRA_RE = re.compile(r"番外|外传|后传|前传|特别篇|番外篇|小剧场")


def _first_match(patterns: list[re.Pattern[str]], text: str) -> str:
    """按规则顺序取第一个非空捕获组（对齐 NCM1 ``_first_match``）。"""
    for pattern in patterns:
        match = pattern.search(text)
        if match:
            value = match.group(1).strip()
            if value:
                return value
    return ""


def extract_title_author(head: str) -> tuple[str, str]:
    """从正文头部提取 ``(meta_title, meta_author)``。

    核验口径对齐 NCM1 ``parse_txt``：作者命中后剥掉尾部「著 / 作」；再命中章标题 /
    书名号 / 超长（>24）/ 小标题排除规则时判为无效作者，返回空串，宁可没有作者也不
    拿章标题 / 正文小标题去报作者冲突。
    """
    meta_title = _first_match(TITLE_PATTERNS, head)
    author = _first_match(AUTHOR_PATTERNS, head)
    if author:
        author = re.sub(r"\s*(?:著|作)$", "", author).strip()
    if author and (
        SUSPECT_AUTHOR_RE.search(author)
        or re.search(r"[《》〈〉]", author)
        or len(author) > 24
        or NOT_A_NAME_RE.search(author)
    ):
        author = ""  # 宁可没有元数据作者，也不要拿章标题/正文小标题当作者去报「作者冲突」
    return meta_title, author


def detect_extra(chapters: list[str], tail: str) -> bool:
    """番外线索：末 20 章标题或正文尾部命中番外类词即判为含番外（对齐 NCM1 L299）。"""
    return bool(EXTRA_RE.search(" ".join(chapters[-20:])) or EXTRA_RE.search(tail[-2000:]))
