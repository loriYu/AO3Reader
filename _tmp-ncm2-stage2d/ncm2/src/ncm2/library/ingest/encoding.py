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
    # 解码结果可信度：False 表示可读性不达门槛 / 含替换符 / 疑似乱码，
    # 不得作为正常正文入库，须交人工复核。解码成功 ≠ 正文内容正确。
    reliable: bool = True
    # 不可信原因（reliable=False 时填充，供任务中心 / 导入结果明确展示）；
    # 可信时为空串。
    unreliable_reason: str = ""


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


def _readable_ratio(text: str) -> float:
    """可读字符占比；控制字符（除常见空白）不计入可读，拉低占比。"""
    if not text:
        return 0.0
    total = 0
    good = 0
    for ch in text:
        total += 1
        o = ord(ch)
        if ch.isspace() or (ch.isascii() and ch.isalnum()) or _is_cjk(ch) or ch in _CJK_PUNCT:
            good += 1
        elif o < 32 or o == 127:
            if ch not in ("\t", "\n", "\r"):
                good -= 1
    return good / total


# 可信度门槛：latin-1 可解码任意字节，门槛收得更严，避免乱码误入库。
_RATIO_GB18030 = 0.60
_RATIO_LATIN1 = 0.70
# 替换符（U+FFFD）占比上限：非 latin-1 双门槛之一；超过即判不可信。
_RATIO_FFFD = 0.005
# 异常控制字符占比上限（除 \t \n \r 外的 <32 或 127）。
_RATIO_CONTROL = 0.005
# 源文件里以 UTF-8 编码落盘的 U+FFFD（E F F B D）字节序列，用于区分
# "源文件自带丢字字符" 与 "解码过程中产生的替换符"。
_SOURCE_FFFD_BYTES = "�".encode("utf-8")


def _count_source_fffd(data: bytes) -> int:
    """统计原始字节流中以 UTF-8 形式编码的 U+FFFD 出现次数（非重叠）。"""
    return data.count(_SOURCE_FFFD_BYTES)


def _split_fffd(text: str, data: bytes) -> tuple[int, int]:
    """拆分替换符：返回 (解码产生的替换符数, 源文件自带替换符数)。

    当前候选链全部使用 strict 解码，codec 不插入替换符；保留拆分口径，
    便于将来接入 errors='replace' 路径时区分两类来源。
    """
    total = text.count("�")
    source = _count_source_fffd(data)
    return max(0, total - source), source


def _control_char_stats(text: str) -> tuple[int, int]:
    """返回 (NUL 数量, 异常控制字符数量)。"""
    nul = 0
    ctrl = 0
    for ch in text:
        o = ord(ch)
        if ch == "\x00":
            nul += 1
        elif o < 32 or o == 127:
            if ch not in ("\t", "\n", "\r"):
                ctrl += 1
    return nul, ctrl


def _assess_reliable(encoding: str, text: str, data: bytes) -> tuple[bool, str]:
    """判定解码可信度，返回 ``(reliable, 不可信原因)``。

    - latin-1：可解码任意字节，只看严格可读率，不以替换符占比作为放行保证；
    - 其他编码：可读率与替换符占比双门槛，替换符区分源自带与解码产生；
    - NUL / 异常控制字符按既有拒绝规则拦截。
    """
    if not text:
        return False, "正文为空"

    n = len(text)
    decoded_fffd, source_fffd = _split_fffd(text, data)
    ratio = _readable_ratio(text)
    nul, ctrl = _control_char_stats(text)

    if nul > 0:
        return False, "含 NUL 空字符"
    if ctrl / n > _RATIO_CONTROL:
        return False, "异常控制字符占比过高"

    if encoding == "latin-1":
        # latin-1 严格模式不产生替换符；即便替换符占比低也不放行，只看可读率。
        if ratio >= _RATIO_LATIN1:
            return True, ""
        return False, "latin-1 兜底可读率不达门槛"

    if ratio < _RATIO_GB18030:
        return False, "可读率不达门槛"
    if decoded_fffd / n > _RATIO_FFFD:
        return False, "解码替换符占比过高（疑似乱码）"
    if source_fffd / n > _RATIO_FFFD:
        return False, "源文件自带替换符占比过高"
    return True, ""


def decode_bytes(data: bytes) -> DecodedText:
    """按候选顺序探测编码并返回解码文本。

    全部候选均解码失败时上抛 :class:`EncodingError`；空文件同样上抛。
    注意：latin-1 可解码任意字节，其结果 ``reliable`` 由可读性门槛判定，
    低可信结果不抛错、交由调用方记待复核条目，不静默丢弃原始字节。
    """
    if not data:
        raise EncodingError("文件为空，无内容可解码")

    # 显式 BOM 优先判定。解码成功只说明符合 UTF-8 编码规则，仍须过可读性门槛，
    # 不得在快捷分支直接判可信。
    if data[:3] == b"\xef\xbb\xbf":
        text_bom = data[3:].decode("utf-8")
        rel, why = _assess_reliable("utf-8-sig", text_bom, data)
        return DecodedText(
            text=text_bom, encoding="utf-8-sig", resolved=False,
            reliable=rel, unreliable_reason=why,
        )
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            text = data.decode("utf-16")
            rel, why = _assess_reliable("utf-16", text, data)
            return DecodedText(
                text=text, encoding="utf-16", resolved=True,
                reliable=rel, unreliable_reason=why,
            )
        except UnicodeDecodeError:
            pass

    # UTF-8 最严格：合规 ≠ 正文可读，仍过可读性 + 替换符双门槛；源文件自带
    # 极少量 U+FFFD 不再被一票否决，占比超阈值才判不可信。
    try:
        text_utf8 = data.decode("utf-8")
        rel, why = _assess_reliable("utf-8", text_utf8, data)
        return DecodedText(
            text=text_utf8.lstrip(_BOM).rstrip(), encoding="utf-8",
            resolved=False, reliable=rel, unreliable_reason=why,
        )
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
    rel, why = _assess_reliable(enc, text, data)
    return DecodedText(
        text=text.lstrip(_BOM).rstrip(), encoding=enc, resolved=resolved,
        reliable=rel, unreliable_reason=why,
    )
