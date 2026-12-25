"""解析入口：按扩展名分派。"""
from __future__ import annotations

from pathlib import Path

from .base import ParseResult
from .epub import parse_epub
from .pdf_mobi import parse_mobi_like, parse_pdf
from .txt import parse_txt


def parse_novel(path: str | Path, chapter_patterns: list[str] | None = None) -> ParseResult:
    path = Path(path)
    suffix = path.suffix.lower()
    try:
        if suffix == ".txt":
            return parse_txt(path, chapter_patterns)
        if suffix == ".epub":
            return parse_epub(path)
        if suffix == ".pdf":
            return parse_pdf(path)
        if suffix in (".mobi", ".azw", ".azw3"):
            return parse_mobi_like(path)
        return ParseResult(fmt=suffix.lstrip("."), error=f"不支持的格式：{suffix}")
    except MemoryError:
        return ParseResult(fmt=suffix.lstrip("."), error="文件过大，内存不足")
    except Exception as exc:  # noqa: BLE001
        return ParseResult(fmt=suffix.lstrip("."), error=f"未预期的解析异常：{exc}")
