"""元数据提取：文件名解析、同名 sidecar JSON 配对与字段合并。

口径：
- 提取规则保持保守、可解释；旧版完整词库（作者分隔、平台别名、标题清洗）归后续对齐，
  本轮不以题材 / 作者名硬猜平台；
- 缺作者置空并标 ``author_pending``；缺书名回退到去扩展名文件名；
- sidecar JSON 同名 ``.json`` 提供结构化元数据，非空字段覆盖文件名提取；JSON 非法 /
  缺失时静默回退，不中断入库。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..validation import clean_author
from . import normalize, source_platform, tag_taxonomy, txt_meta
from .models import ExtractedMeta

# 文件名作者 / 书名分隔符。
_NAME_SEPARATORS = (" - ", " — ", " – ", " · ", " _ ", "-", "—", "–", "·", "_")
_BOOK_TITLE_BRACKET = re.compile(r"[《〈]([^《〈》〉]+)[》〉]")

# sidecar 允许的字段（忽略其余键，避免误读）。
_SIDECAR_KEYS = ("title", "author", "summary", "tags", "series", "source_platform", "completion")


def _strip_extension(name: str) -> str:
    return Path(name).stem


def _parse_filename(stem: str) -> tuple[str, str, bool]:
    """从文件名拆 (title, author, title_from_filename)。

    优先识别 ``作者《书名》``；否则按首个分隔符拆 ``作者-书名``；都失败则整段作书名。
    """
    author = ""
    title = ""

    m = _BOOK_TITLE_BRACKET.search(stem)
    if m:
        title = m.group(1).strip()
        outside = (stem[: m.start()] + stem[m.end():]).strip()
        author = clean_author(outside)
        return title, author, True

    for sep in _NAME_SEPARATORS:
        if sep in stem:
            left, right = stem.split(sep, 1)
            left, right = left.strip(), right.strip()
            if left and right:
                author = clean_author(left)
                title = right
                return title, author, True

    return stem.strip(), "", True


def _tags_to_text(raw: object) -> str:
    if raw is None:
        return ""
    if isinstance(raw, list):
        return " ".join(str(x).strip() for x in raw if str(x).strip())
    return str(raw).strip()


def load_sidecar_json(txt_path: Path) -> dict[str, object]:
    """读取同名 ``.json`` sidecar；缺失 / 非法 / 非对象时返回空 dict。"""
    sidecar = txt_path.with_suffix(".json")
    if not sidecar.exists():
        return {}
    try:
        data = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: data[k] for k in _SIDECAR_KEYS if k in data}


def extract_meta(
    txt_path: Path,
    body: str,
    *,
    archive_name: str = "",
    parent_name: str = "",
) -> ExtractedMeta:
    """汇总文件名提取、sidecar JSON 与正文首行候选，得到入库元数据。

    标签 / 平台候选：sidecar 非空即透传、不覆盖；sidecar 为空时才由 ``extract_tags``
    / ``detect_source`` 三级识别补入，纯抽取结果记入 ``tags_extracted`` /
    ``platform_extracted`` 留痕可追踪。认不出一律留空，不按题材、作者名或文风猜。
    """
    stem = _strip_extension(txt_path.name)
    title, author, title_from_name = _parse_filename(stem)
    sidecar = load_sidecar_json(txt_path)

    def _scalar(key: str) -> str:
        value = sidecar.get(key)
        return "" if value is None else str(value).strip()

    title = _scalar("title") or title
    author = clean_author(_scalar("author") or author)
    summary = _scalar("summary")
    series = _scalar("series")
    sidecar_platform = _scalar("source_platform")
    completion = _scalar("completion") or "未知"
    sidecar_tags = _tags_to_text(sidecar.get("tags"))

    # 正文头部规则候选（NCM1 parsers/txt.py 五组规则）：标题 / 作者独立保留为候选线索，
    # 不覆盖文件名 / sidecar 已有值；作者过章标题 / 书名号 / 超长 / 小标题排除核验，
    # 无效则留空，不猜测。最终 ``title`` 优先级：sidecar > 文件名 > 正文规则 > 通用首行。
    head = body[: txt_meta.HEAD_CHARS]
    body_title, body_author = txt_meta.extract_title_author(head)
    if not title and body_title:
        title = body_title

    # 正文首行候选：独立短行（≤40 字、无句末标点）且文件名无书名时，作为标题候选；
    # 本轮不覆盖文件名 / JSON / 正文规则给出的标题，仅留作后续识别归组的线索。
    if not title:
        first_line = next((ln.strip() for ln in body.splitlines() if ln.strip()), "")
        if first_line and len(first_line) <= 40 and first_line[-1] not in "。！？":
            title = first_line

    if not author and body_author:
        author = clean_author(body_author)

    author_pending = not author

    # 标签候选：sidecar 标签优先；空则由标签体系抽取（文件名括号 / 头部 / 简介）。
    summary_text = summary.strip() or tag_taxonomy.summary_of(head)
    extracted_tag_list = tag_taxonomy.extract_tags(head, stem, summary_text)
    tags_extracted = tag_taxonomy.as_json(extracted_tag_list)
    tags = sidecar_tags or tags_extracted

    # 平台候选：sidecar 优先；空则三级识别（文件名 → 包名/目录名 → 正文首尾水印）；
    # 都认不出回退旧 9 站归一线索，仍不向入库字段填猜测值。
    tail = body[-400:]
    archive_hint = f"{parent_name} {archive_name}".strip()
    detected_platform = source_platform.detect_source(stem, archive_hint, head, tail)
    platform_extracted = detected_platform

    if sidecar_platform:
        final_platform = sidecar_platform
        plat = normalize.normalize_platform(sidecar_platform)
    elif detected_platform:
        final_platform = detected_platform
        plat = normalize.PlatformNorm(
            standard=detected_platform, known=True, source="detect_source", hit_alias=""
        )
    else:
        final_platform = ""
        plat = normalize.normalize_platform(stem)

    return ExtractedMeta(
        title=title[:255],
        author=author,
        series=series[:255],
        summary=summary[:2000],
        tags=tags[:500],
        source_platform=final_platform[:40],
        completion=completion,
        author_pending=author_pending,
        title_from_filename=title_from_name,
        meta_title=body_title[:255],
        normalized_title=normalize.normalize_title(title),
        normalized_author=normalize.normalize_author(author),
        normalized_platform=plat.standard[:40],
        platform_known=plat.known,
        platform_source=plat.source,
        platform_hit_alias=plat.hit_alias[:40],
        tags_extracted=tags_extracted[:500],
        platform_extracted=platform_extracted[:40],
    )
