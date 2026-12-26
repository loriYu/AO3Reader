"""历史标题标签恢复 · 只读调查配套隔离测试（C-标签恢复 / 调查批次）。

本批为**只读调查**，不实现标签回填、不写正式库、不连正式资料目录。

下列纯函数仅在测试内自包含，模拟下一阶段「从原始文件名抽取候选标签 → 关联资料 →
拼装预览」的口径，用于在隔离临时 SQLite 与临时夹具上验证：

- 候选标签只来自 `book_files.original_name`（原始文件名），不凭题材/作者名硬猜；
- 候选能可靠关联回具体 `book_id`；
- 预览把拟恢复标签放到简介第一行，原简介正文完整保留，标题/作者原样不动；
- 括号内容属于书名正文（书名号内、含句子、过长）时判为歧义，不自动提取；
- 预览阶段不落库：不改 title / author / summary / tags，不臆造候选。

真实资料库 / 归档库 / 备份快照在本环境不可达，故本文件只验证隔离逻辑与既有骨架，
不代表真实资料的恢复率；真实样本统计须待后续能访问正式库后另行实测。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.db.database import Database
from ncm2.library.orm import BookFileRow, BookRow

# 与 NCM1 identify.BRACKETS 对齐的成对括号对（调查口径，仅作候选抽取边界）。
_BRACKETS = [
    re.compile(r"（([^（）]{0,120})）"),
    re.compile(r"\(([^()]{0,120})\)"),
    re.compile(r"【([^【】]{0,120})】"),
    re.compile(r"\[([^\[\]]{0,120})\]"),
    re.compile(r"［([^［］]{0,120})］"),
    re.compile(r"〈([^〈〉]{0,120})〉"),
    re.compile(r"『([^『』]{0,120})』"),
    re.compile(r"「([^「」]{0,120})」"),
    re.compile(r"〔([^〔〕]{0,120})〕"),
]

# 歧义判据：含句末标点 / 超长 / 纯书名主体（下一阶段人工确认判据的调查口径）。
_SENTENCE_PUNCT = re.compile(r"[。！？!?]")
_AMBIGUOUS_MAX = 24


# 书名号整体：其中的括号视为书名正文，不参与标签候选。
_BOOK_MARK = re.compile(r"《[^《》]*》|〈[^〈〉]*〉")


def _bracket_inner(name: str) -> list[str]:
    """返回原始文件名中各括号片段（候选，未做标签词表归并）。

    书名号《》〈〉整体先移除，其内部括号属于书名正文，不当标签。
    """
    out: list[str] = []
    outside = _BOOK_MARK.sub(" ", name or "")
    for pattern in _BRACKETS:
        for m in pattern.findall(outside):
            inner = m.strip()
            if inner:
                out.append(inner)
    return out


def _is_ambiguous(inner: str) -> bool:
    """括号内容是否属于书名正文 / 存疑，不能自动当标签。"""
    if _SENTENCE_PUNCT.search(inner):
        return True
    if len(inner) > _AMBIGUOUS_MAX:
        return True
    return False


def extract_candidates(original_name: str) -> list[dict[str, str]]:
    """从原始文件名抽取候选标签；每条标注证据来源与是否需人工确认。

    返回 [{ "tag": 片段, "evidence": "original_name", "review": "manual"|"auto" }]。
    本批词表未迁入，民间写法一律标 ``manual``（需人工确认），不自动归并。
    """
    candidates: list[dict[str, str]] = []
    for inner in _bracket_inner(original_name):
        if _is_ambiguous(inner):
            continue
        candidates.append({"tag": inner, "evidence": "original_name", "review": "manual"})
    return candidates


def build_preview_summary(existing_summary: str, recovered_tags: list[str]) -> str:
    """拼装预览简介：标签置首行，原简介正文完整保留在其后。

    仅生成预览字符串，不写库。标签行与原简介之间空一行；原简介为空时不留空行。
    """
    tags = [t.strip() for t in (recovered_tags or []) if t and t.strip()]
    body = (existing_summary or "").strip()
    if not tags:
        return existing_summary or ""
    head = "、".join(tags)
    return f"{head}\n\n{body}" if body else head


B1 = "b1000000000000000000000000000001"
B2 = "b2000000000000000000000000000002"
B3 = "b3000000000000000000000000000003"
B4 = "b4000000000000000000000000000004"


@pytest.fixture()
def env(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    rows = [
        # 1：CP 向标签（瓶邪 = 张起灵×吴邪）挂在前缀方括号。
        (B1, "一件快递引发的惨案", "wenjiuhe", "一段围绕快递展开的故事。",
         "【瓶邪】一件快递引发的惨案 - wenjiuhe.txt"),
        # 2：民间写法标签串，不在既有词表内。
        (B2, "无名之书", "佚名", "正文内容概要。",
         "[H1][缓读][高效文][重填文] 无名之书 - 佚名.txt"),
        # 3：书名号内括号是书名正文一部分，歧义，不自动提取。
        (B3, "浮生六记", "佚名", "沈复自传散文。",
         "《浮生六记（补注本）》- 佚名.txt"),
        # 4：原始文件名缺失，不得臆造候选。
        (B4, "孤本", "佚名", "无可考。", ""),
    ]
    with db.session() as s:
        for book_id, title, author, summary, original_name in rows:
            s.add(BookRow(
                book_id=book_id, title=title, author=author, summary=summary,
                tags="",
            ))
            s.add(BookFileRow(
                file_id=book_id.replace("b", "f", 1), book_id=book_id,
                source_path=f"/tmp/ingest/{book_id}.txt",
                sha256="0" * 64, size=1, original_name=original_name,
            ))
    yield db
    db.close()


def _files_for(db: Database, book_id: str) -> list[BookFileRow]:
    with db.session() as s:
        return list(s.scalars(select(BookFileRow).where(BookFileRow.book_id == book_id)))


def _book(db: Database, book_id: str) -> BookRow:
    with db.session() as s:
        return s.get(BookRow, book_id)


def test_candidates_linked_to_book_original_name(env: Database):
    """案例1：候选来自 original_name 且能关联回正确 book_id。"""
    files = _files_for(env, B1)
    assert len(files) == 1
    candidates = extract_candidates(files[0].original_name)
    assert [c["tag"] for c in candidates] == ["瓶邪"]
    assert all(c["evidence"] == "original_name" for c in candidates)
    # 关联关系：book_id 与候选一一对应，不错配到其他资料。
    assert {f.book_id for f in files} == {B1}


def test_unknown_colloquial_tags_marked_manual(env: Database):
    """案例2：H1/缓读/高效文/重填文 作为候选，全部标人工确认，不自动归并。"""
    original = _files_for(env, B2)[0].original_name
    candidates = extract_candidates(original)
    tags = {c["tag"] for c in candidates}
    assert tags == {"H1", "缓读", "高效文", "重填文"}
    assert all(c["review"] == "manual" for c in candidates)


def test_book_title_body_bracket_is_ambiguous_not_tag(env: Database):
    """案例3：书名号内「补注本」属书名正文，不被当成标签。"""
    original = _files_for(env, B3)[0].original_name
    assert extract_candidates(original) == []


def test_no_original_name_no_guessed_candidate(env: Database):
    """案例4：缺 original_name 时不臆造候选。"""
    assert extract_candidates(_files_for(env, B4)[0].original_name) == []


def test_preview_keeps_title_author_summary_intact(env: Database):
    """预览拼装只生成新简介字符串；库内 title/author/summary 保持原样。"""
    before = _book(env, B1)
    old_summary = before.summary
    candidates = extract_candidates(_files_for(env, B1)[0].original_name)
    preview = build_preview_summary(old_summary, [c["tag"] for c in candidates])

    assert preview.startswith("瓶邪")
    assert old_summary in preview  # 原简介正文完整保留
    # 预览阶段不落库。
    after = _book(env, B1)
    assert after.title == before.title
    assert after.author == before.author
    assert after.summary == old_summary
    assert after.tags == ""


def test_preview_empty_summary_keeps_tag_line(env: Database):
    """原简介为空时，预览只保留标签行，不留多余空行。"""
    preview = build_preview_summary("", ["高效文", "重填文"])
    assert preview == "高效文、重填文"


def test_preview_full_retain_when_no_candidate(env: Database):
    """无候选标签时，预览简介与原简介一致，不追加空标签行。"""
    assert build_preview_summary("本来就有的简介。", []) == "本来就有的简介。"
