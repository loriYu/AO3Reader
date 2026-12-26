"""历史标题标签恢复 · 只读调查配套隔离测试（A26 调查批次）。

【证据边界 · 务必先读】
本批为**只读调查**，不实现标签回填、不写正式库、不连正式资料目录。
下列 ``extract_candidates`` / ``build_preview_summary`` 是**测试文件内自包含的模拟纯函数**，
**未调用任何 NCM2 生产服务**，也未接入生产的候选提取、书籍关联、预览视图或回填链路。
它们只在临时 SQLite + 临时夹具上模拟下一阶段的候选抽取 / 预览拼装口径，用于核对：

- 候选标签只来自 `book_files.original_name`（原始文件名），不凭题材 / 作者名硬猜；
- 候选能按模拟的版本口径关联回具体 `book_id`；
- 预览把拟恢复标签放到简介第一行，原简介正文（含首尾空白、换行）逐字节保留；
- 括号内容属于书名正文（书名号《》内）时判为歧义，不自动提取；
- 预览阶段不落库：不改 title / author / summary / tags，不臆造候选。

真实资料库 / 归档库 / 备份快照在本环境不可达，故本文件只验证隔离模拟逻辑，
**不代表生产候选提取、真实版本核对、真实关联或回填链路已接通**，也不代表真实资料的
恢复率；真实样本统计须待后续能访问正式库后另行实测。

【括号口径来源】括号正则与 NCM1 固定参考 SHA `eaa36658` 快照
`modules/identify.py` 的 `BRACKETS`（L19–L34）逐一对齐，共 **9 种**成对括号：
（）、()、【】、[]、［］、〈〉、『』、「」、〔〕。本测试未额外增减括号类型。
注意：NCM1 中 〈〉 也在 `BRACKETS` 内（L27），是被剥离的标签括号，**不是**书名号；
书名号兜底只认《》（`BOOK_TITLE_RE` L59）。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.db.database import Database
from ncm2.library.orm import BookFileRow, BookRow

# 与 NCM1 identify.BRACKETS 对齐的 9 种成对括号（调查口径，仅作候选抽取边界）。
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

# 书名号整体：仅《》内的括号视为书名正文，不参与标签候选。
# （NCM1 书名号兜底只认《》；〈〉是标签括号，不在此整体移除。）
_BOOK_MARK = re.compile(r"《[^《》]*》")


def _bracket_inner(name: str) -> list[str]:
    """返回原始文件名中各括号片段（候选，未做标签词表归并）。

    《》整体先移除，其内部括号属于书名正文，不当标签。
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

    返回 [{ "tag": 片段, "evidence": "original_name", "review": "manual" }]。

    【未实现口径】本批**未迁入** NCM1 内置词表（version / status / quality），也未实现
    “词表命中即自动分类”的归并逻辑；所有片段一律标 ``manual``（需人工确认），
    不自动判定为版本 / 状态 / 质量标签。是否可自动分类须待下一阶段接入词表后另行验证。
    """
    candidates: list[dict[str, str]] = []
    for inner in _bracket_inner(original_name):
        if _is_ambiguous(inner):
            continue
        candidates.append({"tag": inner, "evidence": "original_name", "review": "manual"})
    return candidates


def build_preview_summary(existing_summary: str, recovered_tags: list[str]) -> str:
    """拼装预览简介：标签置首行，原简介正文完整保留在其后。

    仅生成预览字符串，不写库。标签行与原简介之间空一行；**原简介正文逐字节保留**
    （不做 ``.strip()``，首尾空白与内部换行都原样保留）；原简介为空时不留空行。
    """
    tags = [t.strip() for t in (recovered_tags or []) if t and t.strip()]
    body = existing_summary or ""
    if not tags:
        return existing_summary or ""
    head = "、".join(tags)
    return f"{head}\n\n{body}" if body else head


B1 = "b1000000000000000000000000000001"
B2 = "b2000000000000000000000000000002"
B3 = "b3000000000000000000000000000003"
B4 = "b4000000000000000000000000000004"
B5 = "b5000000000000000000000000000005"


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
        # 5：一本多文件 / 多版本场景（模拟口径，真实版本身份核对链路未接通）。
        # 当前版本文件 original_name 不带标签；旧版文件 original_name 带民间标签。
        # 测试内用 CURRENT_FILES 集合模拟“版本核对后认定的当前版文件”，
        # 旧版文件不在集合内，其标签不得自动混入当前版候选。
        s.add(BookRow(book_id=B5, title="当前版书名", author="佚名",
                      summary="当前版简介。", tags=""))
        s.add(BookFileRow(
            file_id="f500000000000000000000000000005a", book_id=B5,
            source_path="/tmp/ingest/b5_current.txt",
            sha256="1" * 64, size=1, original_name="当前版书名 - 佚名.txt",
        ))
        s.add(BookFileRow(
            file_id="f500000000000000000000000000005b", book_id=B5,
            source_path="/tmp/ingest/b5_old.txt",
            sha256="2" * 64, size=1, original_name="[H1][重填文] 旧版书名 - 佚名.txt",
        ))
    yield db
    db.close()


# 模拟版本核对后认定的当前版文件（真实版本身份核对属后续生产链路，此处仅隔离模拟）。
CURRENT_FILES = {
    "f500000000000000000000000000005a",
}


def _files_for(db: Database, book_id: str) -> list[BookFileRow]:
    with db.session() as s:
        return list(s.scalars(select(BookFileRow).where(BookFileRow.book_id == book_id)))


def _current_files(db: Database, book_id: str) -> list[BookFileRow]:
    """模拟生产“先按版本身份取当前版文件，再抽候选”的口径。

    真实版本核对（多文件 / 多版本归属）未在本批接通；这里仅按本地 CURRENT_FILES
    白名单过滤，验证“未经过版本核对，旧版标签不会自动挂到当前版”的隔离口径。
    """
    return [f for f in _files_for(db, book_id) if f.file_id in CURRENT_FILES]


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
    # 本批未接入词表自动分类：全部为 manual，不出现 version/status/quality 归并。
    assert all(c["review"] == "manual" for c in candidates)


def test_book_title_body_bracket_is_ambiguous_not_tag(env: Database):
    """案例3：书名号《》内「补注本」属书名正文，不被当成标签。"""
    original = _files_for(env, B3)[0].original_name
    assert extract_candidates(original) == []


def test_angle_bracket_label_is_candidate_not_book_mark(env: Database):
    """〈〉在 NCM1 是标签括号（BRACKETS L27），不作为书名号整体移除。

    正例：独立的 〈瓶邪〉 标签应被抽出；与《》内书名正文括号区分开。
    """
    name = "〈瓶邪〉某本独立标签书 - 佚名.txt"
    candidates = extract_candidates(name)
    assert [c["tag"] for c in candidates] == ["瓶邪"]

    # 反例：《》内书名正文括号仍不抽。
    assert extract_candidates("《浮生六记〈补注本〉》- 佚名.txt") == []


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


def test_preview_preserves_leading_trailing_whitespace_and_newlines(env: Database):
    """原简介首尾空白、内部换行逐字节保留，不用 .strip() 后再声称原样保留。"""
    old_summary = "  首行带前导空格\n\n第二段换行后， 尾部留两行换行。\n\n"
    preview = build_preview_summary(old_summary, ["高效文", "重填文"])
    assert preview == "高效文、重填文\n\n" + old_summary
    # 逐字节比对：标签行之后的正文与原简介完全一致。
    assert preview.split("\n\n", 1)[1] == old_summary


def test_preview_empty_summary_keeps_tag_line(env: Database):
    """原简介为空时，预览只保留标签行，不留多余空行。"""
    preview = build_preview_summary("", ["高效文", "重填文"])
    assert preview == "高效文、重填文"


def test_preview_full_retain_when_no_candidate(env: Database):
    """无候选标签时，预览简介与原简介一致，不追加空标签行。"""
    assert build_preview_summary("本来就有的简介。", []) == "本来就有的简介。"


def test_old_version_tags_not_attached_to_current_book(env: Database):
    """多文件 / 多版本：未经过版本核对，旧版文件名标签不得自动挂到当前版。

    隔离模拟：当前版文件 original_name 无标签；旧版文件带 [H1][重填文]。
    候选只从版本核对认定的当前版文件抽取，旧版标签不混入。
    """
    current = _current_files(env, B5)
    assert len(current) == 1
    candidates = extract_candidates(current[0].original_name)
    assert candidates == []

    # 旧版文件本身的标签仍可被抽取（仅用于核对抽取函数），但必须经版本核对归属后再用；
    # 当前版候选中不得出现 H1 / 重填文。
    old = [f for f in _files_for(env, B5) if f.file_id not in CURRENT_FILES]
    assert len(old) == 1
    old_tags = {c["tag"] for c in extract_candidates(old[0].original_name)}
    assert old_tags == {"H1", "重填文"}
    assert not {c["tag"] for c in candidates} & old_tags
