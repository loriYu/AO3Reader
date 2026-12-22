"""字节编码探测与换码回收。

口径基线（对齐 memory 分级清洗口径）：
- 乱码先换编码重试，救回即不压档；编码探测与正文清洗分开看；
- UTF-8 解码严格，成功且无替换符即高置信采用；UTF-8 失败再依次试 GB18030 / UTF-16；
- 按可读率（CJK / 中文标点 / 字母数字 / 空白）挑选，替换符与不可打印字符惩罚；
- 不把编码问题误判为内容损坏；确实无法解码时上抛 ``EncodingError``，由调用方记失败条目。
"""

from __future__ import annotations

from dataclasses import dataclass

_BOM = "\ufeff"
_CJK_PUNCT = "，。！？；：、“”‘’（）《》〈〉…—·～「」『』〔〕"


class EncodingError(RuntimeError):
    """所有候选编码均无法解码，或文件为空。"""


@dataclass(frozen=True)
class DecodedText:
    text: str
    encoding: str
    # 是否经过换码回收（非 UTF-8 / 非 UTF-8 BOM 救回，或结果含替换符）。
    resolved: bool


def _is_cjk(ch: str) -> bool:
    o = ord(ch)
    return (
        0x4E00 <= o <= 0x9FFF
        or 0x3400 <= o <= 0x4DBF
        or 0x3000 <= o <= 0x303F
        or 0xFF00 <= o <= 0xFFEF
    )


def _readability(text: str) -> int:
    """可读评分：可读字符加分，NUL / 替换符 / 不可打印字符惩罚。"""
    if not text:
        return 0
    score = 0
    for ch in text:
        if ch == "\x00":
            score -= 10
        elif ch == "�":
            score -= 5
        elif (ch.isascii() and ch.isalnum()) or ch.isspace() or _is_cjk(ch) or ch in _CJK_PUNCT:
            score += 1
        else:
            score -= 1
    return score


def decode_bytes(data: bytes) -> DecodedText:
    """按候选顺序探测编码并返回解码文本。

    全部候选均解码失败时上抛 :class:`EncodingError`；空文件同样上抛。
    """
    if not data:
        raise EncodingError("文件为空，无内容可解码")

    # 显式 BOM 优先判定。
    if data[:3] == b"\xef\xbb\xbf":
        return DecodedText(text=data[3:].decode("utf-8"), encoding="utf-8-sig", resolved=False)
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return DecodedText(text=data.decode("utf-16"), encoding="utf-16", resolved=True)
        except UnicodeDecodeError:
            pass

    # UTF-8 最严格：成功且无替换符即直接采用。
    try:
        text_utf8 = data.decode("utf-8")
        if text_utf8.count("�") == 0:
            return DecodedText(text=text_utf8.lstrip(_BOM).rstrip(), encoding="utf-8", resolved=False)
    except UnicodeDecodeError:
        pass

    candidates: tuple[tuple[str, bool], ...] = (
        ("gb18030", True),
        ("utf-16", True),
        ("latin-1", True),
    )

    best: tuple[int, int, str, str, bool] | None = None
    for enc, fallback in candidates:
        try:
            text = data.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
        fffd = text.count("�")
        score = _readability(text)
        if best is None or (score, -fffd) > (best[0], -best[1]):
            best = (score, fffd, enc, text, fallback)

    if best is None:
        raise EncodingError("所有候选编码均无法解码")

    score, fffd, enc, text, fallback = best
    resolved = fallback or fffd > 0 or enc in ("gb18030", "utf-16")
    return DecodedText(text=text.lstrip(_BOM).rstrip(), encoding=enc, resolved=resolved)
