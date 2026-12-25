"""只读候选建议（复用既有 ingest 模块，不另造平行实现）。

口径：
- 原始 ``title`` / ``author`` / ``platform`` 等元数据不得被覆盖；建议结果与原始值
  明确分字段并列；不确定的结果保留待确认语义；
- 复用既有 ``normalize`` / ``tags`` / ``completion`` 模块；不移植整套 taxonomy，
  不改 ``detect_completion`` 三值行为；
- 不接入 NCM1 未接线的 ``byline`` / ``titleclean`` 遗留模块；
- 纯函数：不访问数据库、文件系统、Qt、网络。
"""

from __future__ import annotations

import re

from ..library.ingest import metadata, normalize
from ..library.tags import parse_tags
from ..library.ingest.completion import detect_completion
from . import ad_diagnosis, engine


def _split_filename_stem(stem: str) -> tuple[str, str]:
    """复用既有 ``metadata._parse_filename`` 拆分 (title, author)，作者经 clean_author 规整。"""
    title, author, _ = metadata._parse_filename(stem)
    return title, author


def suggest(
    filename: str,
    body: str,
    *,
    existing_summary: str = "",
    existing_tags: object = None,
    existing_platform: str = "",
    extra_ad_keywords: object = (),
    extra_ad_patterns: object = (),
) -> dict:
    """产出只读候选建议（不覆盖原始值，不回写）。

    参数对应诊断输入；返回结构中的 ``candidate`` / ``normalized`` 字段均为建议线索，
    ``needs_confirm`` 标记是否需要人工确认。额外广告词 / 正则经显式上下文传入。
    """
    raw_name = (filename or "").strip()
    stem = re.sub(r"\.[^.]+$", "", raw_name)

    # 文件名规则清洗候选（规则引擎对 filename 目标的应用结果，仅建议）。
    clean_title_candidate = engine.apply(stem, target="filename")

    title, author = _split_filename_stem(stem)
    normalized_title = normalize.normalize_title(title)
    normalized_author = normalize.normalize_author(author)
    plat = normalize.normalize_platform(existing_platform)

    # 标签容错解析（旧 JSON / 纯串 / 空值均兼容既有口径）。
    parsed_tags = parse_tags(existing_tags)

    # 简介广告诊断（只读建议）。
    summary_diag = ad_diagnosis.diagnose_summary(
        existing_summary,
        extra_ad_keywords=extra_ad_keywords,
        extra_ad_patterns=extra_ad_patterns,
    )

    # 完结三值只读线索，不改三值语义。
    completion = detect_completion(body)

    # 书名相关线索：文件名清洗候选 + 拆分书名。
    title_leads = [lead for lead in (clean_title_candidate, title) if lead]

    return {
        "filename": {
            "raw": raw_name,
            "clean_title_candidate": clean_title_candidate,
            "needs_confirm": bool(clean_title_candidate and clean_title_candidate != stem),
        },
        "title": {
            "original": title,
            "candidate": normalized_title,
            "needs_confirm": bool(title),
        },
        "author": {
            "original": author,
            "candidate": normalized_author,
            "needs_confirm": bool(author),
        },
        "platform": {
            "original": existing_platform,
            "normalized": plat.standard,
            "known": plat.known,
        },
        "tags": {
            "raw": existing_tags if isinstance(existing_tags, str) else "",
            "parsed": parsed_tags,
        },
        "summary_diagnosis": summary_diag,
        "completion": {
            "value": completion,
        },
        "title_leads": title_leads,
    }
