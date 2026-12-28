"""识别基础纯函数：中文数字、字数统计、乱码回逆、文内署名提取。

语义基线：NCM1 固定 SHA ``eaa36658`` 的 ``core/util.py``、``modules/mojibake.py``、
``modules/byline.py``。本模块全部为纯函数：不访问数据库、文件系统、Qt、网络；
相同输入给出确定性结果；不写回、不改名、不删除任何文件。

边界：
- 乱码回逆只处理「GBK 字节被按西文代码页存成 cp437/latin-1 图形符」这一类；
  无法可靠还原时原样返回，不臆造字符；
- 文内署名只抓候选，抓不到返回空串，不按书名 / 题材 / 风格猜测作者；
- 文件名改名（NCM1 ``fix_path``）属受控写回侧，不在本纯函数内执行。
"""

from __future__ import annotations

import re
from typing import Optional

# 中文数字表（对齐 NCM1 ``core/util._CN_NUM``，含繁体「兩」）。
_CN_NUM = {"零": 0, "一": 1, "二": 2, "兩": 2, "两": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9}

_FULLWIDTH_DIGITS = str.maketrans("０１２３４５６７８９", "0123456789")

# ---- 乱码识别 ----
_CJK = re.compile("[一-鿿]")
# 制表符块 / 方块 / 希腊字母 / 上下标 / 数学符号 / 拉丁扩展 / 替换符（对齐 NCM1）。
_SUSPICIOUS = re.compile(
    "[\u2500-\u259f\u03c0-\u03ff\u2070-\u209f\u2200-\u22ff\u2c60-\u2c7f\ufffd]"
)


def _cp437_reverse() -> dict[str, int]:
    table: dict[str, int] = {}
    for value in range(256):
        try:
            ch = bytes([value]).decode("cp437")
        except Exception:  # noqa: BLE001
            continue
        table.setdefault(ch, value)
    return table


_CP437 = _cp437_reverse()


def cn_to_int(token: str) -> Optional[int]:
    """把「一 / 十二 / 二十三 / 一百 / 3」转成整数；无法识别返回 ``None``。

    对齐 NCM1 ``cn_to_int``：先去全角数字，纯阿拉伯数字直接取；支持十 / 拾 /
    百 / 佰 / 千 / 仟 / 万；任一非数字字符即返回 ``None``。
    """
    token = (token or "").strip().translate(_FULLWIDTH_DIGITS)
    if not token:
        return None
    if token.isdigit():
        return int(token)
    if token in _CN_NUM:
        return _CN_NUM[token]
    total, section, number = 0, 0, 0
    for ch in token:
        if ch in _CN_NUM:
            number = _CN_NUM[ch]
        elif ch in ("十", "拾"):
            section += (number or 1) * 10
            number = 0
        elif ch in ("百", "佰"):
            section += (number or 1) * 100
            number = 0
        elif ch in ("千", "仟"):
            section += (number or 1) * 1000
            number = 0
        elif ch in ("万", "萬"):
            total += (section + number) * 10000
            section, number = 0, 0
        else:
            return None
    return total + section + number


def text_units(text: str) -> tuple[int, int, int, int]:
    """返回 (字符数, 去空白字符数, 中文字符数, 有效字数估算)。

    对齐 NCM1 ``text_units``：有效字数 = 中文字符数 + 连续英文词数。
    """
    text = text or ""
    chars = len(text)
    no_space = len(re.sub(r"\s", "", text))
    chinese = len(re.findall(r"[㐀-䶿一-鿿]", text))
    words = len(re.findall(r"[A-Za-z]+", text))
    return chars, no_space, chinese, chinese + words


def _to_gbk_bytes(text: str) -> tuple[bytes, int]:
    """每个字符反查回一个字节（先 cp437 表，再 latin-1 兜底）；返回 (字节, 无法映射数)。"""
    out = bytearray()
    miss = 0
    for ch in text:
        value = _CP437.get(ch)
        if value is None:
            code = ord(ch)
            if code < 0x100:
                value = code
            else:
                miss += 1
                continue
        out.append(value)
    return bytes(out), miss


def looks_mojibake(text: str) -> bool:
    """判断文本是否像「GBK 被当西文编码」留下的乱码（已含汉字则不是）。"""
    if not text:
        return False
    if _CJK.search(text):
        return False
    ascii_count = sum(1 for ch in text if ch.isascii() and ch.isprintable())
    suspicious = len(_SUSPICIOUS.findall(text))
    others = len(text) - ascii_count
    if suspicious < 4 or len(text) < 10:
        return False
    return suspicious >= max(4, others * 0.35)


def decode_mojibake(text: str) -> str:
    """尝试还原这类乱码；还原不可信时原样返回。"""
    if not looks_mojibake(text):
        return text
    raw, miss = _to_gbk_bytes(text)
    if not raw or miss:
        return text
    for encoding in ("gb18030", "gbk"):
        try:
            fixed = raw.decode(encoding)
        except Exception:  # noqa: BLE001
            continue
        if not _CJK.search(fixed):
            continue
        bad = sum(1 for ch in fixed if ch == "�" or (ord(ch) < 0x20 and ch not in "\t\r\n"))
        if bad:
            continue
        cjk = len(_CJK.findall(fixed))
        if cjk >= 2 or cjk >= len(fixed) * 0.2:
            return fixed
    return text


def decode_inline(text: str) -> str:
    """长文案里夹着的乱码片段（引号内）就地还原；其余原样保留。"""
    if not text:
        return text
    return re.sub(r"「([^」]*)」", lambda m: "「" + decode_mojibake(m.group(1)) + "」", text)


# ---- 文内署名提取（对齐 NCM1 ``modules/byline.py``）----

_AUTHOR_COLON = re.compile(r"作\s*者\s*[：:∶﹕꞉︰;；]\s*([^\r\n【\[（(《]{1,25})")
_AUTHOR_ZHU = re.compile(r"^\s*([^\s\d０-９，。、：:；;！？!？《》〈〉（）()\[\]【】]{1,12})\s*著\s*$")
_BY_INLINE = re.compile(r"(?<![A-Za-z])\s*[bB][yY]\s*[：:]?\s*([^\s_，,。()（）【】\[\]『』《》〈〉]{2,25})")
_BAD_NAME = re.compile(
    r"简介|内容简介|文案|正文|标签|字数|分类|更新|作者|书名|作品名|完结|连载|番外|推荐|整理|校对|www|http|\.com"
)


def _clean_byline(name: str) -> str:
    name = (name or "").strip().strip(" -_—–－·.,，。")
    return name[:24]


def extract_author_byline(text: str) -> str:
    """从正文文本抓文内署名；抓不到返回空串。

    扫描顺序：开头「作者：」行 → 行尾「xxx 著」→ 中文后 `by xxx`；
    只取第一个有效候选，避免把引文 / 章标题误当作者。
    """
    if not text:
        return ""

    m = _AUTHOR_COLON.search(text[:800])
    if m:
        name = _clean_byline(m.group(1))
        if name and not _BAD_NAME.search(name):
            return name

    for line in text.splitlines()[:80]:
        m = _AUTHOR_ZHU.match(line.strip())
        if m:
            name = _clean_byline(m.group(1))
            if name and not _BAD_NAME.search(name):
                return name

    m = _BY_INLINE.search(text[:800])
    if m:
        name = _clean_byline(m.group(1))
        if name and not _BAD_NAME.search(name):
            return name

    return ""
