"""PDF / MOBI / AZW / AZW3 解析。

PDF：能提取文字就参与查重与比较，扫描图片型或加密 PDF 保留原样并记录原因。
MOBI/AZW/AZW3：只做基础头信息探测，不做正文解析，保留原样并记录原因。
"""
from __future__ import annotations

import re
from pathlib import Path

from ...core.util import text_units
from .base import ParseResult


def parse_pdf(path: str | Path, maxpages: int = 30) -> ParseResult:
    path = Path(path)
    result = ParseResult(fmt="pdf")
    try:
        from pdfminer.high_level import extract_text
    except ImportError:
        result.error = "缺少 pdfminer.six，无法解析 PDF 正文"
        return result
    try:
        text = extract_text(str(path), maxpages=maxpages) or ""
    except Exception as exc:  # noqa: BLE001
        result.error = f"PDF 解析失败（可能已加密或损坏）：{exc}"
        return result

    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < 200:
        result.error = "未能提取到足够文字（可能是扫描图片型 PDF）"
        return result

    result.ok = True
    result.text = text
    result.chars, result.chars_no_space, result.chinese_chars, result.effective_chars = text_units(text)
    result.head_sample = text[:20000]
    result.tail_sample = text[-5000:]
    result.note = f"PDF 仅提取前 {maxpages} 页文字参与比较，排版信息不保留"
    return result


def parse_mobi_like(path: str | Path) -> ParseResult:
    """MOBI/AZW/AZW3 只做容器探测。"""
    path = Path(path)
    fmt = path.suffix.lower().lstrip(".")
    result = ParseResult(fmt=fmt)
    try:
        with open(path, "rb") as fh:
            head = fh.read(120)
        if b"BOOKMOBI" in head:
            result.error = "MOBI/AZW 正文解析未实现，已原样保留"
            result.note = "文件为有效 MOBI 容器，请在后续版本解析或直接保留"
        else:
            result.error = "无法确认的 MOBI/AZW 容器头"
    except Exception as exc:  # noqa: BLE001
        result.error = f"读取失败：{exc}"
    return result
