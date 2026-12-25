"""解析结果的统一结构。"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ParseResult:
    ok: bool = False
    fmt: str = ""
    encoding: str = ""
    text: str = ""
    chars: int = 0
    chars_no_space: int = 0
    chinese_chars: int = 0
    effective_chars: int = 0
    chapter_count: int = 0
    first_chapter: str = ""
    last_chapter: str = ""
    chapter_titles: list[str] = field(default_factory=list)
    meta_title: str = ""
    meta_author: str = ""
    meta_summary: str = ""
    head_sample: str = ""
    tail_sample: str = ""
    has_extra: bool = False
    error: str = ""
    note: str = ""

    @property
    def state(self) -> str:
        if self.ok and self.error:
            return "partial"
        return "ok" if self.ok else "failed"
