"""文件命名规范化。

推荐格式：
    书名 - 作者.txt
    三体 - 刘慈欣（精校版）.txt
    三体 - 刘慈欣（番外）.txt
    三体.txt（作者未知）
完结状态、质量标记、卷册信息只存数据库，不写进文件名。
"""
from __future__ import annotations

import re

INVALID_CHARS_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
SPACE_RE = re.compile(r"\s+")
MAX_BASE_LEN = 120
# 只认「更N」「完结」这两类纯版本标记；番外/精校版/卷册等标签要保留，
# 否则同一本书的正文和番外会被并成同一个云端路径，互相覆盖。
VERSION_TAG_RE = re.compile(r"[（(]\s*(?:更\s*\d+|已?完结|连载中?)\s*[）)]")


def sanitize(text: str, max_len: int = MAX_BASE_LEN) -> str:
    text = text or ""
    text = INVALID_CHARS_RE.sub(" ", text)
    text = text.replace("\u3000", " ").strip()
    text = SPACE_RE.sub(" ", text)
    text = text.strip(" .")
    if len(text) > max_len:
        text = text[:max_len].rstrip(" .")
    return text


def authors_to_text(author: str) -> str:
    parts = [p.strip() for p in re.split(r"[,，、/&;；]+", author or "") if p.strip()]
    return "、".join(parts[:3])


def strip_version_tags(filename: str) -> str:
    """云端文件名去掉「（更N）」「（完结）」这类纯版本标记，保留番外/精校版等标签。

    本地文件名继续带更号，用来区分版本；云端用这个稳定名，一本书永远只占一个路径，
    更新时直接覆盖，不会出现「更20」和「更21」两份并存，也不会产生 (1)。
    """
    name = (filename or "").strip()
    if not name:
        return name
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    base = VERSION_TAG_RE.sub("", stem)
    base = SPACE_RE.sub(" ", base).strip(" .")
    if not base:
        base = stem.strip() or "未命名"
    return f"{base}.{ext}" if ext else base


def build_name(
    title: str,
    author: str = "",
    version_tags: list[str] | None = None,
    kind: str = "main",
    ext: str = "txt",
    extra_suffix: str = "",
) -> str:
    """生成规范文件名（不含路径）：`书名 - 作者.扩展名`。

    版本号与形态标注（更N、1v2、合集、番外全、修订版…）只存数据库字段，
    一律不进文件名。参数保留只为兼容调用方，值不再参与命名。
    """
    title = sanitize(title) or "未命名"
    author = sanitize(authors_to_text(author))
    base = f"{title} - {author}" if author else title

    ext = (ext or "txt").lstrip(".").lower()
    name = f"{base}.{ext}"
    if len(name) > MAX_BASE_LEN + 20:
        keep = MAX_BASE_LEN + 20 - len(ext) - 1
        base = base[: max(10, keep)].rstrip(" .")
        name = f"{base}.{ext}"
    return name


def versioned_name(
    title: str,
    author: str = "",
    version_tags: list[str] | None = None,
    kind: str = "main",
    ext: str = "txt",
) -> str:
    """历史/非当前版本的落盘名：裸名 + 版本标签，避免和当前版本的文件撞名。

    只在「同目录已经躺着旧版本」需要让位时使用，正常命名一律走 build_name。
    """
    bare = build_name(title, author, [], kind, ext)
    stem, dot, ext_part = bare.rpartition(".")
    tags: list[str] = []
    for tag in version_tags or []:
        tag = sanitize(tag, 20)
        if tag and tag not in tags:
            tags.append(tag)
    if not tags:
        return bare
    return f"{stem}{''.join(f'（{t}）' for t in tags)}.{ext_part}"
