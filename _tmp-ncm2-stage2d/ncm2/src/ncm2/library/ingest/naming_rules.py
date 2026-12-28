"""文件命名规范化纯函数（对齐 NCM1 ``modules/naming.py``）。

推荐格式：``书名 - 作者.txt``。完结状态、质量标记、卷册信息只存数据库字段，
不写进文件名。本模块只产出规范文件名 / 剥离后的文件名，不执行改名、不碰文件系统。
"""

from __future__ import annotations

import re

INVALID_CHARS_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
SPACE_RE = re.compile(r"\s+")
MAX_BASE_LEN = 120
# 只认「更N」「完结」这类纯版本标记；番外 / 精校版 / 卷册等标签保留，避免
# 同一本书的正文和番外被并成同一个路径互相覆盖。
VERSION_TAG_RE = re.compile(r"[（(]\s*(?:更\s*\d+|已?完结|连载中?)\s*[）)]")


def sanitize(text: str, max_len: int = MAX_BASE_LEN) -> str:
    """替换文件名非法字符、规整空白并截断到 ``max_len``。"""
    text = text or ""
    text = INVALID_CHARS_RE.sub(" ", text)
    text = text.replace("　", " ").strip()
    text = SPACE_RE.sub(" ", text)
    text = text.strip(" .")
    if len(text) > max_len:
        text = text[:max_len].rstrip(" .")
    return text


def authors_to_text(author: str) -> str:
    """多作者合并：按分隔符拆分去重取前 3，用顿号连接。"""
    parts = [p.strip() for p in re.split(r"[,，、/&;；]+", author or "") if p.strip()]
    return "、".join(parts[:3])


def strip_version_tags(filename: str) -> str:
    """去掉纯版本标记括号（更N / 完结 / 连载），保留番外 / 精校版等标签。

    用于云端稳定名：一本书只占一个路径，更新直接覆盖，不出现更号多份并存。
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
    """生成规范文件名（不含路径）：``书名 - 作者.扩展名``。

    版本号与形态标注（更N、1v2、合集、番外全、修订版…）只存数据库字段，不进文件名；
    ``version_tags / kind / extra_suffix`` 参数保留只为兼容调用方，值不参与命名。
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
    """历史 / 非当前版本落盘名：裸名 + 版本标签，避免和当前版本撞名。

    只在同目录已躺着旧版本需要让位时使用；正常命名一律走 :func:`build_name`。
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
