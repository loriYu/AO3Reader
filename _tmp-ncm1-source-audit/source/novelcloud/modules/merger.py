"""多卷正文合并 / 番外合并。

合并输出统一为 TXT：UTF-8 无 BOM、CRLF 换行，只拼接不改写正文。
"""
from __future__ import annotations

import re
from pathlib import Path

SEPARATOR = "\n\n" + "=" * 30 + "\n\n"
CHAPTER_SPLIT_RE = re.compile(r"(?m)^[\s\u3000]*第[0-9０-９零一二三四五六七八九十百两]{1,12}[章节回](?:[^\n]{0,50})?$")


def _part_title(part: dict) -> str:
    return (part.get("title") or "").strip()


def merge_parts(parts: list[dict], include_headings: bool = True) -> str:
    """parts: [{"title": "第1卷", "text": "...", "order": 1}]"""
    ordered = sorted(parts, key=lambda p: (p.get("order", 0), p.get("title", "")))
    chunks = []
    for part in ordered:
        text = (part.get("text") or "").strip()
        if not text:
            continue
        title = _part_title(part)
        if include_headings and title:
            # 不重复添加：如果正文开头已经是同一个标题就跳过
            head = text.splitlines()[0].strip() if text else ""
            if not (head and head.replace(" ", "") == title.replace(" ", "")):
                chunks.append(f"{title}\n\n{text}")
            else:
                chunks.append(text)
        else:
            chunks.append(text)
    return SEPARATOR.join(chunks)


def merge_extra_files(items: list[dict]) -> tuple[str, list[str]]:
    """番外合并：按编号排序，无编号按原文件名；返回 (文本, 警告列表)。"""
    warnings: list[str] = []
    numbered, unnumbered = [], []
    for item in items:
        match = re.search(r"(?:番外)?\s*([0-9０-９]{1,3})", item.get("name", ""))
        number = int(match.group(1).translate(str.maketrans("０１２３４５６７８９", "0123456789"))) if match else 0
        if number:
            numbered.append((number, item))
        else:
            unnumbered.append(item)
    numbered.sort(key=lambda pair: pair[0])
    if numbered and unnumbered:
        warnings.append("部分番外有编号、部分无编号，顺序按“编号在前、其余按文件名”排列，请确认")
    parts = [{"title": item.get("title") or "", "text": item.get("text") or "", "order": index}
             for index, (_num, item) in enumerate(numbered)]
    parts += [{"title": item.get("title") or "", "text": item.get("text") or "", "order": len(parts) + i}
              for i, item in enumerate(sorted(unnumbered, key=lambda it: it.get("name", "")))]
    return merge_parts(parts), warnings


def write_txt(path: str | Path, text: str) -> Path:
    """UTF-8 无 BOM + CRLF。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write(text)
        fh.flush()
    return path


def verify_merged(path: str | Path, min_chars: int) -> tuple[bool, str]:
    path = Path(path)
    if not path.exists():
        return False, "合并文件不存在"
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return False, "合并结果不是合法 UTF-8"
    if raw.startswith(b"\xef\xbb\xbf"):
        return False, "合并结果意外带 BOM"
    if len(text) < min_chars:
        return False, "合并结果字符数明显少于预期"
    return True, ""
