"""待确认/详情时的原文档预览：按本地路径或归档 ZIP 读取文件开头。"""
from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path

from .parsers.epub import parse_epub
from .parsers.txt import decode_lenient, detect_encoding

HEAD_BYTES = 512 * 1024
MAX_CHARS = 6000
EPUB_LIMIT_BYTES = 40 * 1024 * 1024

# 预览编码选择：value 为空表示自动；其余为 Python 编码名。
PREVIEW_ENCODINGS = [
    ("自动识别", ""),
    ("UTF-8", "utf-8"),
    ("UTF-8 (BOM)", "utf-8-sig"),
    ("GB18030 / GBK", "gb18030"),
    ("BIG5", "big5"),
    ("UTF-16 LE", "utf-16-le"),
    ("UTF-16 BE", "utf-16-be"),
]


def _decode_preview(raw: bytes, encoding: str = "") -> tuple[str, str, float]:
    """按手动编码或自动识别解码预览文本，返回 (text, used_encoding, bad_ratio)。"""
    if encoding:
        try:
            text = raw.decode(encoding, errors="replace")
        except (LookupError, UnicodeError) as exc:
            return f"（编码 {encoding} 无法解码：{exc}）", encoding, 1.0
        ratio = text.count("\ufffd") / max(1, len(text))
        return text, encoding, ratio
    guessed = detect_encoding(raw)
    text, used, ratio = decode_lenient(raw, guessed)
    return text, used, ratio



def readable_files(detail: dict) -> list[dict]:
    """列出可读版本：本地文件还在的优先；本地已删的从归档 ZIP 里读。"""
    items: list[dict] = []
    for content in detail.get("contents") or []:
        kind = content.get("kind") or "main"
        for file_row in content.get("files") or []:
            local = None
            archived = None
            for loc in file_row.get("locations") or []:
                path = Path(loc.get("path") or "")
                if loc.get("kind") == "local" and path.is_file():
                    local = path
                    break
                if loc.get("kind") == "archive" and loc.get("state") == "verified":
                    inner = loc.get("note") or ""
                    if path.is_file() and inner:
                        archived = (path, inner)
            if local is None and archived is None:
                continue
            path_text = str(local) if local is not None else str(archived[0])
            inner_name = "" if local is not None else archived[1]
            label_prefix = "【当前版】" if file_row.get("is_current") else "【另一版】"
            source = "正文" if kind == "main" else "番外"
            display_name = file_row.get("current_name", local.name if local else Path(inner_name).name)
            if local is None:
                label_prefix = "【归档版】" + label_prefix.strip("【】") + "·"
                display_name = Path(inner_name).name
            items.append(
                {
                    "label": (label_prefix + source + f" · {display_name}"),
                    "path": path_text,
                    "archive_inner": inner_name,
                    "file_id": file_row.get("file_id") or "",
                    "format": (file_row.get("format") or Path(display_name).suffix.lstrip(".")).lower(),
                    "is_current": bool(file_row.get("is_current")),
                    "chars": file_row.get("chars") or 0,
                    "chapter_count": file_row.get("chapter_count") or 0,
                    "first_chapter": file_row.get("first_chapter") or "",
                    "last_chapter": file_row.get("last_chapter") or "",
                    "original_name": file_row.get("original_name") or "",
                    "parse_state": file_row.get("parse_state") or "",
                    "compare_note": file_row.get("compare_note") or "",
                    "created_at": file_row.get("created_at") or "",
                    "size": file_row.get("size") or 0,
                }
            )
    items.sort(key=lambda item: (not item["is_current"], item["label"]))
    return items


def read_head(path: str, fmt: str, limit_chars: int = MAX_CHARS, archive_inner: str = "",
              encoding: str = "") -> dict:
    """读文件开头若干字。返回 {ok, text, note, size, meta_title, meta_author}。

    ``archive_inner`` 非空时，``path`` 是归档 ZIP 的路径，直接从包内流式读取；
    TXT 不落盘，EPUB 只临时解压到系统临时目录。
    ``encoding`` 非空时强制用该编码解码 TXT 预览，用于自动识别失败时人工指定。
    """
    file_path = Path(path)
    if archive_inner:
        try:
            with zipfile.ZipFile(file_path) as zf:
                info = zf.getinfo(archive_inner)
                size = int(info.file_size)
                if (fmt or "").lower() == "txt":
                    with zf.open(info) as src:
                        raw = src.read(min(size, HEAD_BYTES))
                    text, used_encoding, ratio = _decode_preview(raw, encoding)
                    text = text[:limit_chars]
                    prefix = f"手动编码 {used_encoding}" if encoding else f"编码 {used_encoding}"
                    note = f"归档包 {file_path.name} · 包内 {archive_inner} · {prefix}"
                    if ratio > 0.02:
                        note += f"（约 {ratio:.0%} 字符无法识别，可换编码再试）"
                    return {"ok": True, "text": text, "note": note, "size": size}
                if (fmt or "").lower() == "epub" and size <= EPUB_LIMIT_BYTES:
                    with tempfile.TemporaryDirectory(prefix="ncm_archive_preview_") as tmp:
                        target = Path(tmp) / Path(archive_inner).name
                        target.write_bytes(zf.read(info))
                        result = parse_epub(target)
                    if not result.ok:
                        return {"ok": False, "note": result.error or "EPUB 解析失败", "size": size}
                    return {
                        "ok": True,
                        "text": (result.head_sample or result.text or "")[:limit_chars],
                        "note": f"归档包 {file_path.name} · EPUB 临时解压预览",
                        "size": size,
                        "meta_title": result.meta_title,
                        "meta_author": result.meta_author,
                    }
                return {"ok": False, "note": f"归档条目 {archive_inner} 暂不支持预览", "size": size}
        except (KeyError, zipfile.BadZipFile, OSError, RuntimeError) as exc:
            return {"ok": False, "note": f"无法读取归档包：{exc}", "size": 0}

    try:
        size = file_path.stat().st_size
    except OSError as exc:
        return {"ok": False, "note": f"无法读取文件：{exc}", "size": 0}

    if fmt == "epub":
        if size > EPUB_LIMIT_BYTES:
            return {"ok": False, "note": "EPUB 超过 40MB，未预览（点“用默认程序打开”可查看）", "size": size}
        result = parse_epub(file_path)
        if not result.ok:
            return {"ok": False, "note": result.error or "EPUB 解析失败", "size": size}
        text = (result.head_sample or result.text or "")[:limit_chars]
        return {
            "ok": True,
            "text": text,
            "note": f"EPUB 元数据：书名「{result.meta_title or '无'}」 作者「{result.meta_author or '无'}」",
            "size": size,
            "meta_title": result.meta_title,
            "meta_author": result.meta_author,
        }

    if fmt == "txt":
        with file_path.open("rb") as fh:
            raw = fh.read(min(size, HEAD_BYTES))
        text, used_encoding, ratio = _decode_preview(raw, encoding)
        text = text[:limit_chars]
        prefix = f"手动编码 {used_encoding}" if encoding else f"编码 {used_encoding}"
        if ratio > 0.02:
            note = f"{prefix}（约 {ratio:.0%} 字符无法识别，可换编码再试）；只显示开头 {len(text)} 字"
        else:
            note = f"{prefix}；只显示开头 {len(text)} 字，改书名/作者前可先核对正文"
        return {
            "ok": True,
            "text": text,
            "note": note,
            "size": size,
        }

    return {"ok": False, "note": f"暂不支持预览 {fmt.upper()}，请点“用默认程序打开”直接查看", "size": size}
